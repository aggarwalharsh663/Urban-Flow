# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
"""
UF-03 with the REAL detection models (no stand-ins): videos go through the web API and the bounded jobs.

Needs ultralytics, PyTorch and the model files in backend/. Without them the tests are skipped: that is a missing
part of the installation, not a fault of the application. test_uf03_video_jobs.py covers everything else.
"""
import importlib.util
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import main
import security_config
from services import detection, video_tracker

BACKEND = Path(__file__).resolve().parents[1]
MODELS = {"yolo": "yolov8n.pt", "vit": detection.VIT_MODEL_FILE, "india": detection.INDIA_MODEL_FILE}

pytestmark = pytest.mark.skipif(
    any(importlib.util.find_spec(name) is None for name in ("ultralytics", "torch")),
    reason="real ML packages (ultralytics, torch) are not installed",
)


@pytest.fixture(scope="module")
def street_clip(tmp_path_factory):
    """Three seconds of a real street photo with a bus, the camera slowly comes closer."""
    import ultralytics
    photo = cv2.imread(str(Path(ultralytics.__file__).parent / "assets" / "bus.jpg"))
    if photo is None:
        pytest.skip("the sample photo of ultralytics is not installed")
    h, w = photo.shape[:2]
    path = tmp_path_factory.mktemp("street") / "bus.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (w, h))
    for i in range(30):
        m = i * 2
        writer.write(cv2.resize(photo[m:h - m, m * w // h:w - m * w // h], (w, h)))
    writer.release()
    return path


@pytest.fixture(params=list(MODELS))
def model(request, monkeypatch, tmp_path):
    weights = BACKEND / MODELS[request.param]
    if not weights.is_file():
        pytest.skip(f"{weights.name} is not installed")
    monkeypatch.setenv("YOLO_MODEL_PATH", str(weights))
    monkeypatch.setattr(detection, "_model", None)
    monkeypatch.setattr(video_tracker, "_RESULT_CACHE_ON", False)
    for name in ("uploads", "reports"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main, "REPORT_DIR", tmp_path / "reports")
    assert detection.get_detection_status()["model_name"] == weights.name
    return request.param


@pytest.fixture
def client():
    api = TestClient(main.app)
    api.headers["X-API-Token"] = security_config.get_or_create_api_token()
    return api


def test_single_video(client, model, street_clip, tmp_path):
    answer = client.post("/api/analyse-video", files={"file": ("bus.mp4", street_clip.read_bytes())})
    assert answer.status_code == 200, answer.text
    report = answer.json()
    assert sum(report["counts"].values()) >= 1, "the bus was not found"
    assert report["analysis_provider"] == "local-yolo"
    assert (main.UPLOAD_DIR / Path(report["annotated_url"]).name).stat().st_size > 10_000
    # The job runner must not change a result
    direct = detection.analyse_video(street_clip, tmp_path)
    assert report["counts"] == direct["counts"] and report["detections"] == direct["detections"]


def test_four_videos_give_the_same_result_as_one_after_the_other(client, model, street_clip, tmp_path):
    files = {f"{d.lower()}_file": (f"{d}.mp4", street_clip.read_bytes()) for d in main.DIRECTIONS}
    answer = client.post("/api/analyse-multi-video", files=files, data={"sample_fps": "3"})
    assert answer.status_code == 200, answer.text
    report = answer.json()
    assert set(report["annotated_files"]) == set(main.DIRECTIONS)
    for d in main.DIRECTIONS:
        alone = video_tracker.analyse_directional_video_clip(street_clip, d, tmp_path, 3.0)
        assert report["directional_metrics"][d] == alone["metrics"]
        assert report["counts"][d] == alone["effective_demand"]
        assert alone["sampled_frames"] >= 9


def test_a_damaged_video_next_to_a_good_one(client, model, street_clip):
    """Both use the same loaded model at the same time. Only the damaged one fails."""
    good, start = street_clip.read_bytes(), threading.Barrier(2)

    def send(content):
        start.wait()
        return client.post("/api/analyse-video", files={"file": ("a.mp4", content)})
    with ThreadPoolExecutor(2) as pool:
        ok, bad = pool.map(send, (good, good[:32] + bytes(5000)))
    assert (ok.status_code, bad.status_code) == (200, 400), (ok.text, bad.text)
    assert sum(ok.json()["counts"].values()) >= 1
    assert len(list(main.UPLOAD_DIR.glob("*.mp4"))) == 1


def test_a_timeout_during_real_detection_frees_the_model(client, model, street_clip, monkeypatch):
    detection._get_model().predict(np.zeros((640, 640, 3), np.uint8), verbose=False)  # load it outside the time limit
    runner = main.AnalysisJobRunner(
        main.AnalysisJobRunner().limits.__class__(video_timeout=1), slots=security_config.InferenceConcurrencyManager()
    )
    monkeypatch.setattr(main, "JOBS", runner)
    monkeypatch.setattr(video_tracker, "_junction_sample_indices", lambda *a: list(range(30)))
    real, slow = detection._detect_candidates, threading.Event()

    def slow_detection(*args, **kwargs):
        slow.wait(0.2)
        return real(*args, **kwargs)
    monkeypatch.setattr(detection, "_detect_candidates", slow_detection)
    answer = client.post("/api/analyse-video", files={"file": ("bus.mp4", street_clip.read_bytes())})
    assert answer.status_code == 504 and answer.json()["code"] == "analysis_timeout"
    for _ in range(200):
        if not runner.status()["active"]:
            break
        slow.wait(0.05)
    assert runner.status()["active"] == 0 and not list(main.UPLOAD_DIR.iterdir())
    assert detection.get_inference_lock().acquire(timeout=1)
    detection.get_inference_lock().release()
