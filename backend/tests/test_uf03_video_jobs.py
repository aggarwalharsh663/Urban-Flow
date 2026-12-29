# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
UF-03: bounded video jobs, cancellation, cleanup and errors without internal details.

These tests need NO detection model: the analysis function is replaced by a stand-in. Everything else is real, that
is the web server, the uploads, the threads and the files. OpenCV is needed. The tests with the real YOLO and VIT
models are in test_uf03_real_models.py.
"""
import logging
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest
import uvicorn

import main
import security_config
from security_config import InferenceConcurrencyManager, InvalidMediaError, OperationCancelledError
from services import analysis_jobs, detection, error_log, video_tracker
from services.analysis_jobs import AnalysisJobRunner, JobLimits

SECRET = r"boom at C:\Users\someone\secret\model.pt token=abc123 DATABASE_URL=postgres://user:pw@host/db"
IMAGE, VIDEO, MULTI = "/api/analyse-image", "/api/analyse-video", "/api/analyse-multi-video"


# ---- a real server ---------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def base_url():
    warmup, main.warmup_model = main.warmup_model, lambda **_: True
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(15)
    main.warmup_model = warmup


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    for name in ("uploads", "reports"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)


@pytest.fixture
def limits(monkeypatch):
    """Install a job runner with the given limits."""
    def install(**values) -> AnalysisJobRunner:
        settings = {"max_jobs": 2, "max_queued": 0, "queue_wait": 0.3, **values}
        runner = AnalysisJobRunner(JobLimits(**settings), slots=InferenceConcurrencyManager())
        monkeypatch.setattr(main, "JOBS", runner)
        return runner
    return install


@pytest.fixture
def post(base_url):
    headers = {"Host": "127.0.0.1:8000", "X-API-Token": security_config.get_or_create_api_token()}

    def send(path, files=None, timeout=30, **data):
        if files is None:
            # Every upload is another video: the same one twice at once is refused (UF-11)
            clip = CLIP + uuid.uuid4().bytes
            files = {"file": ("road.mp4", clip)} if path != MULTI else {"north_file": ("n.mp4", clip), "east_file": ("e.mp4", CLIP)}
        return httpx.post(base_url + path, headers=headers, files=files, data=data, timeout=timeout)
    send.headers = headers
    return send


def _clip() -> bytes:
    import tempfile
    path = Path(tempfile.mkdtemp()) / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 240))
    for i in range(25):
        writer.write(np.full((240, 320, 3), i * 5, np.uint8))
    writer.release()
    return path.read_bytes()


CLIP = _clip()
PICTURE = cv2.imencode(".jpg", np.full((240, 320, 3), 90, np.uint8))[1].tobytes()


class Analyser:
    """Stand-in for the analysis: keeps the upload open and writes a picture, like the real one.
    A test can set `seconds` to 0 to let running jobs end, so nothing depends on the speed of the computer."""

    def __init__(self, seconds=0.0, error=None, obeys=True):
        self.seconds, self.error, self.obeys = seconds, error, obeys
        self.running = self.peak = self.calls = self.cancelled = 0
        self.lock = threading.Lock()

    def __call__(self, source, output_dir, cancellation_check=None, sample_fps=None):
        path = source if isinstance(source, Path) else next(iter(source.values()))
        with self.lock:
            self.calls += 1
            self.running += 1
            self.peak = max(self.peak, self.running)
        try:
            picture = output_dir / f"{path.stem}-annotated.jpg"
            picture.write_bytes(PICTURE)
            start = time.monotonic()
            with path.open("rb"):
                while time.monotonic() < start + self.seconds:
                    if self.obeys and cancellation_check():
                        self.cancelled += 1
                        raise OperationCancelledError("cancelled")
                    time.sleep(0.01)
                if self.error:
                    raise self.error
            return {
                "counts": dict.fromkeys(main.DIRECTIONS, 1), "total_count": 4, "detections": [],
                "annotated_filename": picture.name,
            }
        finally:
            with self.lock:
                self.running -= 1


@pytest.fixture
def analyser(monkeypatch):
    def install(**options) -> Analyser:
        fake = Analyser(**options)
        for name in ("analyse_image", "analyse_video", "analyse_multi_directional_videos"):
            monkeypatch.setattr(main, name, fake)
        return fake
    return install


def together(*calls):
    results = [None] * len(calls)

    def run(i):
        results[i] = calls[i]()
    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def until(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def uploads():
    return sorted(p.name for p in main.UPLOAD_DIR.iterdir())


def idle(runner):
    return until(lambda: runner.status()["active"] == 0)


def assert_clean(response):
    text = response.text + str(dict(response.headers))
    for word in ("Traceback", "Error(", "secret", "abc123", "postgres", ":\\", "someone", ".py", str(main.UPLOAD_DIR)):
        assert word not in text, word
    body = response.json()
    assert body["ok"] is False and body["error"] == body["detail"] and body["error"]


# ---- normal work -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", [VIDEO, MULTI])
def test_a_video_is_analysed_and_its_files_stay(post, limits, analyser, path):
    runner, fake = limits(), analyser()
    response = post(path)
    assert response.status_code == 200, response.text
    assert response.json()["counts"] == dict.fromkeys(main.DIRECTIONS, 1)
    assert fake.calls == 1 and idle(runner)
    videos = [n for n in uploads() if n.endswith(".mp4")]
    assert len(videos) == (1 if path == VIDEO else 2)
    assert not [n for n in uploads() if n.startswith(".tmp_")]
    assert not {str((main.UPLOAD_DIR / n).resolve()) for n in videos} & main.GLOBAL_STORAGE_MANAGER.active_files()


def test_simultaneous_requests_wait_and_never_exceed_the_limit(post, limits, analyser):
    runner, fake = limits(max_jobs=2, max_queued=10, queue_wait=20), analyser(seconds=0.2)
    answers = together(*[lambda p=p: post(p) for p in (VIDEO, MULTI, VIDEO, MULTI, VIDEO, MULTI)])
    assert [a.status_code for a in answers] == [200] * 6
    assert fake.calls == 6 and fake.peak == 2 and idle(runner)


def test_the_server_answers_others_during_a_multi_video_job(post, limits, analyser, base_url):
    limits()
    fake = analyser(seconds=60)
    job = threading.Thread(target=post, args=(MULTI,))
    job.start()
    assert until(lambda: fake.running)
    start = time.monotonic()
    assert httpx.get(base_url + "/api/health", headers=post.headers).json()["analysis_jobs"]["active"] == 1
    assert time.monotonic() - start < 5 and fake.running
    fake.seconds = 0
    job.join()


# ---- refused uploads -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name, content, part", [
    ("road.exe", CLIP, "Unsupported"),
    ("road.mp4", b"", "empty"),
    ("road.mp4", b"MZ" + b"x" * 200, "does not match"),
    ("road.mp4", CLIP[:32] + b"\0" * 3000, ""),  # correct start, no video inside
    ("road.mp4", CLIP[: len(CLIP) // 2], ""),  # cut off
])
@pytest.mark.parametrize("path, field", [(VIDEO, "file"), (MULTI, "west_file")])
def test_invalid_and_corrupted_videos(post, limits, analyser, path, field, name, content, part):
    runner, fake = limits(), analyser()
    response = post(path, {field: (name, content)})
    assert response.status_code == 400 and part in response.json()["error"]
    assert_clean(response)
    assert name not in response.text
    assert fake.calls == 0 and idle(runner) and uploads() == []


def test_one_bad_file_of_several_removes_all(post, limits, analyser):
    runner, fake = limits(), analyser()
    response = post(MULTI, {"north_file": ("n.mp4", CLIP), "south_file": ("s.mp4", CLIP[:900])})
    assert response.status_code == 400 and response.json()["error"].startswith("South: ")
    assert fake.calls == 0 and idle(runner) and uploads() == []


def test_a_broken_picture_does_not_show_its_path(post, limits, analyser):
    runner = limits()
    analyser()
    response = post(IMAGE, {"file": ("a.jpg", b"\xff\xd8\xff\xe0" + b"x" * 500)})
    assert response.status_code == 400
    assert_clean(response)
    assert idle(runner) and uploads() == []


def test_too_large_and_impossible_timing_are_refused_early(post, limits, analyser, monkeypatch):
    runner, fake = limits(), analyser()
    monkeypatch.setattr(main, "MAX_VIDEO_UPLOAD_SIZE_BYTES", 1000)
    assert post(MULTI).status_code == 413
    response = post(VIDEO, green_budget=40, yellow_seconds=10, all_red_seconds=10)
    assert response.status_code == 400 and "Cycle budget" in response.json()["error"]
    assert fake.calls == 0 and idle(runner) and uploads() == []


# ---- timeout ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", [VIDEO, MULTI])
def test_timeout_stops_the_work(post, limits, analyser, path):
    runner, fake = limits(video_timeout=0.6, multi_video_timeout=0.6), analyser(seconds=20)
    response = post(path)
    assert response.status_code == 504 and response.json()["code"] == "analysis_timeout"
    assert_clean(response)
    assert idle(runner) and fake.cancelled == 1 and uploads() == []


def test_a_worker_that_does_not_stop_keeps_its_slot(post, limits, analyser):
    """The old code freed the slot at the timeout, so the limit was not real."""
    runner, fake = limits(max_jobs=1, video_timeout=0.6), analyser(seconds=60, obeys=False)
    assert post(VIDEO).status_code == 504
    assert fake.running == 1 and runner.status()["active"] == 1
    assert post(VIDEO).status_code == 429 and fake.peak == 1
    assert uploads()
    fake.seconds = 0
    assert idle(runner) and uploads() == []  # Windows cannot delete it earlier: the worker has it open
    assert post(VIDEO).status_code == 200


# ---- failures --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("error", [
    RuntimeError(SECRET), ValueError(SECRET), KeyError(SECRET), FileNotFoundError(2, "No such file", r"C:\secret\a.mp4"),
    MemoryError(SECRET), SystemExit(SECRET), StopIteration(SECRET), cv2.error(SECRET),
], ids=lambda e: type(e).__name__)
@pytest.mark.parametrize("path", [IMAGE, VIDEO, MULTI])
def test_internal_errors_stay_inside(post, limits, analyser, path, error):
    """The original UF-03 proof: the exception text was the HTTP answer."""
    runner = limits()
    analyser(error=error)
    response = post(path, {"file": ("a.jpg", PICTURE)} if path == IMAGE else None)
    assert response.status_code == 500 and response.json()["code"] == "analysis_failed"
    assert_clean(response)
    assert idle(runner) and uploads() == []


def test_errors_written_for_the_user_are_shown(post, limits, analyser):
    limits()
    analyser(error=InvalidMediaError("The video is too short."))
    response = post(VIDEO)
    assert response.status_code == 400 and response.json()["error"] == "The video is too short."


def test_a_failing_job_does_not_touch_another_one(post, limits, analyser, monkeypatch):
    runner, good = limits(), analyser(seconds=1.0)
    bad = Analyser(error=SystemExit("stop"))
    monkeypatch.setattr(main, "analyse_video", bad)
    answers = together(lambda: post(MULTI), lambda: post(VIDEO))
    assert [a.status_code for a in answers] == [200, 500]
    assert good.cancelled == 0 and idle(runner)
    assert len([n for n in uploads() if n.endswith(".mp4")]) == 2  # only those of the good job


def test_many_failures_leave_nothing_behind(post, limits, analyser):
    runner, fake = limits(max_queued=20, queue_wait=20), analyser(error=RuntimeError("x"))
    assert {a.status_code for a in together(*[lambda: post(VIDEO)] * 10)} == {500}
    assert idle(runner) and uploads() == []
    assert until(lambda: not [t for t in threading.enumerate() if t.name == "AnalysisJob"])
    fake.error = None
    assert [a.status_code for a in together(*[lambda: post(VIDEO)] * 2)] == [200, 200]


def test_a_failing_report_removes_the_files(post, limits, analyser, monkeypatch):
    runner = limits()
    analyser()
    monkeypatch.setattr(main, "save_report_atomic", lambda *a, **k: (_ for _ in ()).throw(OSError(SECRET)))
    response = post(VIDEO)
    assert response.status_code == 500
    assert_clean(response)
    assert idle(runner) and uploads() == []


# ---- capacity --------------------------------------------------------------------------------------------------
def test_full_capacity_is_reported_and_nothing_is_skipped(post, limits, analyser):
    runner, fake = limits(max_jobs=1, max_queued=1, queue_wait=60), analyser(seconds=60)
    first = threading.Thread(target=post, args=(VIDEO,))
    first.start()
    assert until(lambda: fake.running)
    second = threading.Thread(target=post, args=(VIDEO,))
    second.start()
    assert until(lambda: runner.status()["waiting"] == 1)
    refused = post(MULTI)
    assert refused.status_code == 429 and refused.json()["code"] == "capacity_exhausted"
    assert refused.headers["retry-after"] == "10"
    assert_clean(refused)
    fake.seconds = 0
    first.join(), second.join()
    assert fake.calls == 2 and idle(runner)


def test_waiting_for_a_slot_ends(post, limits, analyser):
    limits(max_jobs=1, max_queued=3, queue_wait=0.3)
    fake = analyser(seconds=60)
    first = threading.Thread(target=post, args=(VIDEO,))
    first.start()
    assert until(lambda: fake.running)
    assert post(VIDEO).json()["code"] == "capacity_exhausted"
    fake.seconds = 0
    first.join()
    assert fake.calls == 1


def test_no_new_thread_available(post, limits, analyser, monkeypatch):
    runner, fake = limits(), analyser()
    monkeypatch.setattr(runner, "submit", lambda *a: (_ for _ in ()).throw(RuntimeError("can't start new thread")))
    response = post(VIDEO)
    assert response.status_code == 503 and response.json()["code"] == "worker_unavailable"
    assert_clean(response)
    assert fake.calls == 0 and idle(runner) and uploads() == []


def test_one_release_too_many_does_not_raise_the_limit():
    manager = InferenceConcurrencyManager(1)
    manager.release()
    assert manager.acquire(0) and not manager.acquire(0)


# ---- cancellation ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", [VIDEO, MULTI])
def test_a_closed_connection_stops_the_job(post, limits, analyser, path):
    runner, fake = limits(), analyser(seconds=20)
    with pytest.raises(httpx.TimeoutException):
        post(path, timeout=0.8)
    assert idle(runner) and fake.cancelled == 1 and uploads() == []


def test_a_closed_connection_leaves_the_queue(post, limits, analyser):
    runner, fake = limits(max_jobs=1, max_queued=2, queue_wait=60), analyser(seconds=60)
    first = threading.Thread(target=post, args=(VIDEO,))
    first.start()
    assert until(lambda: fake.running)
    with pytest.raises(httpx.TimeoutException):
        post(VIDEO, timeout=0.5)
    assert until(lambda: runner.status()["waiting"] == 0) and fake.running
    fake.seconds = 0
    first.join()
    assert fake.calls == 1


def test_shutdown_stops_running_jobs(post, limits, analyser):
    runner, fake = limits(), analyser(seconds=20)
    answers = []
    job = threading.Thread(target=lambda: answers.append(post(VIDEO)))
    job.start()
    assert until(lambda: fake.running)
    runner.cancel_all()
    job.join(5)
    assert answers[0].status_code == 503 and answers[0].json()["code"] == "analysis_cancelled"
    assert idle(runner) and uploads() == []


# ---- the four-video analysis itself ----------------------------------------------------------------------------
def test_one_failing_clip_stops_the_others_and_keeps_its_error(tmp_path, monkeypatch):
    stopped = []

    def clip(path, direction, out, fps, cancellation_check):
        if direction == "East":
            raise RuntimeError("the real cause")
        assert until(cancellation_check, 5), "the other clips worked on for nothing"
        stopped.append(direction)
        raise OperationCancelledError("cancelled")
    monkeypatch.setattr(video_tracker, "analyse_directional_video_clip", clip)
    paths = {d: tmp_path / f"{d}.mp4" for d in ("North", "East")}
    for p in paths.values():
        p.write_bytes(CLIP)
    with pytest.raises(RuntimeError, match="the real cause"):
        video_tracker.analyse_multi_directional_videos(paths, tmp_path)
    assert stopped == ["North"]


def test_a_vanished_video_is_not_an_empty_road(tmp_path):
    with pytest.raises(InvalidMediaError, match="North"):
        video_tracker.analyse_multi_directional_videos({"North": tmp_path / "gone.mp4"}, tmp_path)


def test_storage_cleanup_leaves_files_of_running_jobs(tmp_path):
    import os
    busy, old = tmp_path / "uploads" / "busy.mp4", tmp_path / "uploads" / "old.mp4"
    for p in (busy, old):
        p.write_bytes(b"x")
        os.utime(p, (1, 1))
    security_config.GLOBAL_STORAGE_MANAGER.mark_active(busy)
    try:
        security_config.cleanup_storage(tmp_path / "uploads", tmp_path / "reports")
    finally:
        security_config.GLOBAL_STORAGE_MANAGER.unmark_active(busy)
    assert busy.exists() and not old.exists()


# ---- missing packages (a problem of the installation, not of the application) ------------------------------------
@pytest.mark.parametrize("case", ["package not installed", "package broken", "model file missing"])
def test_missing_detection_parts_are_reported(post, limits, monkeypatch, case):
    runner = limits()
    monkeypatch.setattr(detection, "_model", None)
    if case == "package not installed":
        monkeypatch.setattr(detection.importlib.util, "find_spec", lambda name: None)
    else:
        monkeypatch.setattr(detection.importlib.util, "find_spec", lambda name: object())
        weights = main.UPLOAD_DIR.parent / "secret.pt"
        monkeypatch.setattr(detection, "_available_model_path", lambda: None if case == "model file missing" else weights)
        monkeypatch.setattr(detection, "verify_model_integrity", lambda path: True)
        monkeypatch.setattr(detection, "configure_pytorch_threads", lambda: None)
        monkeypatch.setitem(sys.modules, "ultralytics", None)
    for path in (VIDEO, MULTI):
        response = post(path)
        assert response.status_code == 503 and response.json()["code"] == "model_unavailable"
        assert_clean(response)
    assert idle(runner) and uploads() == []


def test_a_loading_model_does_not_block_the_server(monkeypatch):
    monkeypatch.setattr(detection, "_model_warmed_up", False)
    monkeypatch.setattr(detection, "get_detection_status", lambda: {"missing_dependencies": [], "model_available": True})
    monkeypatch.setattr(detection, "_model_lock", threading.RLock())
    held, done = threading.Event(), threading.Event()

    def load():
        with detection._model_lock:
            held.set()
            done.wait(10)
    loader = threading.Thread(target=load)
    loader.start()
    held.wait()
    start = time.monotonic()
    assert detection.warmup_model() is True
    assert time.monotonic() - start < 1
    done.set()
    loader.join()


# ---- log and settings ------------------------------------------------------------------------------------------
def test_details_go_to_the_protected_log(post, limits, analyser, tmp_path, monkeypatch, base_url):
    monkeypatch.setenv("URBAN_FLOW_DATA_DIR", str(tmp_path))
    limits()
    analyser(error=RuntimeError(SECRET + " key " + security_config.get_or_create_api_token()))
    log = error_log.configure_error_log()
    try:
        answer = post(VIDEO).json()
        text = log.read_text(encoding="utf-8")
        assert answer["error_id"] in text and "Traceback" in text and r"C:\Users\someone\secret\model.pt" in text
        for value in ("abc123", "user:pw", security_config.get_or_create_api_token()):
            assert value not in text
        for url in ("/uploads/../logs/backend-errors.log", "/uploads/%2e%2e/logs/backend-errors.log", "/logs/backend-errors.log"):
            assert "Traceback" not in httpx.get(base_url + url, headers=post.headers).text
    finally:
        for name in error_log.LOGGED_NAMES:
            logger = logging.getLogger(name)
            for handler in [h for h in logger.handlers if getattr(h, "urban_flow_error_log", False)]:
                logger.removeHandler(handler)
                handler.close()


def test_limits_come_from_the_environment(monkeypatch):
    for name in ("MAX_CONCURRENT_JOBS", "MAX_QUEUED_JOBS", "QUEUE_WAIT_SECONDS", "VIDEO_TIMEOUT_SECONDS"):
        monkeypatch.delenv(f"URBANFLOW_{name}", raising=False)
    assert JobLimits.from_env() == JobLimits()
    monkeypatch.setenv("URBANFLOW_MAX_CONCURRENT_JOBS", "3")
    monkeypatch.setenv("URBANFLOW_VIDEO_TIMEOUT_SECONDS", "90")
    assert (JobLimits.from_env().max_jobs, JobLimits.from_env().video_timeout) == (3, 90)
    for bad in ("0", "-1", "9999", "nan", "many"):
        monkeypatch.setenv("URBANFLOW_MAX_CONCURRENT_JOBS", bad)
        assert JobLimits.from_env().max_jobs == analysis_jobs.MAX_CONCURRENT_INFERENCES
