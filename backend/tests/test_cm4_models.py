# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""CM-4: the model that runs is the model that was chosen, checked and named in the results."""
import hashlib
import os
import re
import shutil
import threading
from pathlib import Path

import numpy as np
import pytest

import security_config
from services import detection, video_tracker

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
NAMES = {0: "person", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 67: "cell phone"}


class FakeYOLO:
    loads: list = []
    names = NAMES

    def __init__(self, path):
        FakeYOLO.loads.append(Path(path).name)
        self.ckpt_path = path


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    import ultralytics

    for name in ("YOLO_MODEL_PATH", "CUSTOM_TRUSTED_MODEL_SHA256", "ALLOW_CUSTOM_UNPINNED_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(security_config, "CUSTOM_TRUSTED_MODEL_SHA256", "")
    monkeypatch.setattr(detection, "_refused", None)
    monkeypatch.setattr(detection, "_model", None)
    monkeypatch.setattr(detection, "_model_warmed_up", False)
    FakeYOLO.loads = []
    monkeypatch.setattr(ultralytics, "YOLO", FakeYOLO)


def own_model(tmp_path, monkeypatch, name="own.pt", trusted=True):
    path = tmp_path / name
    path.write_bytes(b"weights of " + name.encode())
    monkeypatch.setenv("YOLO_MODEL_PATH", str(path))
    if trusted:
        monkeypatch.setenv("CUSTOM_TRUSTED_MODEL_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    return path


# --- choosing ---
def test_default_is_the_first_file_of_the_list():
    expected = next(n for n in detection.MODEL_FILES if (BACKEND / n).is_file())
    detection._get_model()
    assert FakeYOLO.loads == [expected] and detection._model_label() == Path(expected).stem
    assert expected in detection.MODEL_FILES and not detection._uses_vit_model()


def test_chosen_model_is_used(tmp_path, monkeypatch):
    own_model(tmp_path, monkeypatch)
    detection._get_model()
    assert FakeYOLO.loads == ["own.pt"] and detection.get_detection_status()["model_name"] == "own.pt"


@pytest.mark.parametrize("wrong", ["missing.pt", ".", "../../nothing/here.pt"])
def test_missing_chosen_model_is_not_replaced_by_another(tmp_path, monkeypatch, caplog, wrong):
    monkeypatch.setenv("YOLO_MODEL_PATH", str(tmp_path / wrong))
    status = detection.get_detection_status()
    assert status["model_available"] is False and status["model_name"] is None
    assert detection.warmup_model() is False and "YOLO_MODEL_PATH" in caplog.text
    with pytest.raises(detection.ModelUnavailableError, match="YOLO_MODEL_PATH") as error:
        detection._get_model()
    assert str(tmp_path) not in str(error.value) and FakeYOLO.loads == []


def test_no_model_at_all_gives_the_setup_error(monkeypatch):
    monkeypatch.setattr(detection, "MODEL_FILES", ())
    with pytest.raises(detection.ModelUnavailableError, match="not found"):
        detection._get_model()


def test_files_that_change_later_do_not_change_label_settings_or_cache(tmp_path, monkeypatch):
    own_model(tmp_path, monkeypatch, detection.VIT_MODEL_FILE)
    monkeypatch.setitem(security_config.KNOWN_MODEL_HASHES, detection.VIT_MODEL_FILE,
                        hashlib.sha256((tmp_path / detection.VIT_MODEL_FILE).read_bytes()).hexdigest())
    model = detection._get_model()
    stamp = video_tracker._resolved_model_stamp()
    monkeypatch.setenv("YOLO_MODEL_PATH", str(BACKEND / "yolov8n.pt"))
    assert detection._get_model() is model and len(FakeYOLO.loads) == 1
    assert detection._uses_vit_model(model) and detection._model_label() == "urbanflow_vit_weather"
    assert detection.get_detection_status()["model_name"] == detection.VIT_MODEL_FILE
    assert video_tracker._resolved_model_stamp() == stamp != "none"


def test_many_requests_at_once_load_one_model(tmp_path, monkeypatch):
    own_model(tmp_path, monkeypatch)
    found = []
    threads = [threading.Thread(target=lambda: found.append(detection._get_model())) for _ in range(12)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert len(found) == 12 and len({id(m) for m in found}) == 1 and FakeYOLO.loads == ["own.pt"]


def test_no_request_can_name_a_model():
    source = (BACKEND / "main.py").read_text(encoding="utf-8") + (BACKEND / "ipc_worker.py").read_text(encoding="utf-8")
    assert not re.search(r"YOLO_MODEL_PATH|model_path|weights_path|model_file", source)


# --- checksum ---
def test_every_included_model_matches_its_pinned_checksum():
    models = [BACKEND / n for n in security_config.KNOWN_MODEL_HASHES if (BACKEND / n).is_file()]
    models.append(BACKEND / "simulation_model/urbanflow_junction.pt")
    assert {"yolov8n.pt", "urbanflow_vit_weather.pt"} <= {m.name for m in models}
    assert all(security_config.verify_model_integrity(m) for m in models)
    assert set(detection.MODEL_FILES) | {detection.VIT_MODEL_FILE} <= set(security_config.KNOWN_MODEL_HASHES)


@pytest.mark.parametrize("case", ["no checksum", "wrong checksum", "changed standard model", "renamed model"])
def test_bad_checksum_stops_before_loading(tmp_path, monkeypatch, case):
    path = own_model(tmp_path, monkeypatch, "own.pt" if "checksum" in case else "yolov8n.pt", trusted=False)
    if case == "wrong checksum":
        monkeypatch.setenv("CUSTOM_TRUSTED_MODEL_SHA256", "0" * 64)
    elif case == "changed standard model":
        path.write_bytes((BACKEND / "yolov8n.pt").read_bytes() + b"x")
    elif case == "renamed model":
        shutil.copy(BACKEND / "urbanflow_vit_weather.pt", path)
    with pytest.raises(detection.ModelUnavailableError, match="integrity") as error:
        detection._get_model()
    assert FakeYOLO.loads == [] and detection._model is None and str(tmp_path) not in str(error.value)


@pytest.mark.skipif(os.name != "nt", reason="the file lock exists only on Windows")
def test_model_cannot_be_swapped_between_check_and_loading(tmp_path, monkeypatch):
    import ultralytics

    path, tried = own_model(tmp_path, monkeypatch), []

    class Attacker(FakeYOLO):
        def __init__(self, file):
            other = tmp_path / "evil.pt"
            other.write_bytes(b"evil")
            for swap in (lambda: path.write_bytes(b"evil"), lambda: os.replace(other, path), path.unlink):
                with pytest.raises(PermissionError):
                    swap()
                tried.append(1)
            assert Path(file).read_bytes() == b"weights of own.pt"
            super().__init__(file)

    monkeypatch.setattr(ultralytics, "YOLO", Attacker)
    detection._get_model()
    assert len(tried) == 3
    path.write_bytes(b"free again")


@pytest.mark.skipif(os.name != "nt", reason="the file lock exists only on Windows")
def test_model_that_is_being_written_is_not_loaded(tmp_path, monkeypatch):
    path = own_model(tmp_path, monkeypatch)
    with path.open("ab"), pytest.raises(detection.ModelUnavailableError, match="could not be opened") as error:
        detection._get_model()
    assert str(tmp_path) not in str(error.value) and FakeYOLO.loads == []


# --- detection ---
@pytest.mark.parametrize("names", [{0: "car", 1: "bus", 2: "truck", 3: "motorcycle"}, {0: "car", 1: "bus"}, {}])
def test_model_with_other_class_numbers_is_refused(tmp_path, monkeypatch, names):
    own_model(tmp_path, monkeypatch)
    monkeypatch.setattr(FakeYOLO, "names", names)
    with pytest.raises(detection.ModelUnavailableError, match="classes"):
        detection._get_model()
    assert detection._model is None


def test_model_that_knows_only_some_vehicles_is_allowed(tmp_path, monkeypatch):
    own_model(tmp_path, monkeypatch)
    monkeypatch.setattr(FakeYOLO, "names", {0: "person", 2: "car"})
    assert detection._get_model() is not None


def test_broken_model_file_gives_an_error_and_no_count(tmp_path, monkeypatch):
    import ultralytics

    def broken(path):
        raise RuntimeError("broken file")

    own_model(tmp_path, monkeypatch)
    monkeypatch.setattr(ultralytics, "YOLO", broken)
    with pytest.raises(RuntimeError):
        detection._get_model()
    assert detection._model is None


@pytest.mark.parametrize("content", [b"", b"no picture", b"\xff\xd8\xff\xe0 cut off", b"%PDF-1.4"])
def test_broken_picture_gives_an_error(tmp_path, content):
    picture = tmp_path / "a.jpg"
    picture.write_bytes(content)
    with pytest.raises(detection.InvalidMediaError):
        detection.analyse_image(picture, tmp_path)


def test_boxes_of_other_classes_are_never_counted(monkeypatch):
    class Box:
        def __init__(self, number):
            self.cls, self.conf, self.xyxy = np.array([number]), np.array([0.9]), np.array([[500, 300, 600, 400]])

    class Model:
        ckpt_path = str(BACKEND / "yolov8n.pt")

        def predict(self, frame, **kwargs):
            return [type("R", (), {"boxes": [Box(0), Box(67)], "names": NAMES})()]

    found, _, _ = detection._detect_candidates(np.zeros((720, 1280, 3), np.uint8), model=Model())
    assert found == []


# --- descriptions ---
def test_documentation_names_the_real_order_and_start_files():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    table = readme.split("### Which model runs")[1].split("###")[0]
    assert ", ".join(f"`{n}`" for n in detection.MODEL_FILES) in readme.split("### Which model runs")[0]
    assert detection.VIT_MODEL_FILE in table and detection.VIT_MODEL_FILE in (ROOT / "run_vit_demo.py").read_text(encoding="utf-8")
    for bat in ("run-backend-simulation-model.bat", "run-backend-sim-trained.bat"):
        model = re.search(r"YOLO_MODEL_PATH=%CD%\\([^\"]+)", (BACKEND / bat).read_text(encoding="utf-8")).group(1)
        assert bat in table and model.replace("\\", "/") in table


def test_no_vision_transformer_or_accuracy_claims():
    texts = [ROOT / n for n in ("README.md", "README.txt", "VIT-DEMO.md", "SECURITY.md")]
    texts += [p for p in (ROOT / "frontend/src").rglob("*.*") if p.suffix in (".jsx", ".tsx", ".ts", ".js") and "test" not in p.parts]
    for path in texts:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"vision transformer|\d+ ?% (accura|precis)|AI-powered", text, re.I), path.name
