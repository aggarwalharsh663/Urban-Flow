"""The VIT simulation model is used only where it was measured to be better."""
from pathlib import Path

import numpy as np
import pytest

from security_config import KNOWN_MODEL_HASHES, verify_model_integrity
from services import detection

BACKEND = Path(__file__).resolve().parents[1]




class _Box:
    def __init__(self, cls_id, conf, xyxy):
        self.cls, self.conf, self.xyxy = np.array([cls_id]), np.array([conf]), np.array([xyxy])


class _Model:
    def __init__(self, boxes):
        self.boxes, self.conf = boxes, None

    def predict(self, frame, **kwargs):
        self.conf = kwargs["conf"]
        result = type("Result", (), {})()
        result.boxes = [b for b in self.boxes if b.conf[0] >= self.conf]
        result.names = {0: "person", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 67: "cell phone"}
        return [result]


def _count(monkeypatch, name, boxes):
    monkeypatch.setattr(detection, "_available_model_path", lambda: Path(name))
    monkeypatch.setattr(detection, "_is_quad_cctv_grid", lambda frame: False)
    model = _Model(boxes)
    found, _, _ = detection._detect_candidates(np.zeros((720, 1280, 3), np.uint8), model=model)
    return found, model.conf


def test_normal_app_uses_a_standard_model(monkeypatch):
    monkeypatch.delenv("YOLO_MODEL_PATH", raising=False)
    assert detection.MODEL_FILES[0] == "yolov8s.pt"
    assert detection.VIT_MODEL_FILE not in detection.MODEL_FILES


def test_vit_model_matches_its_pinned_hash():
    path = BACKEND / detection.VIT_MODEL_FILE
    if not path.is_file():
        pytest.skip("VIT model not installed")
    assert detection.VIT_MODEL_FILE in KNOWN_MODEL_HASHES
    assert verify_model_integrity(path)


def test_vit_model_keeps_vehicles_at_the_bottom_of_the_picture(monkeypatch):
    boxes = [_Box(2, 0.9, [560, 610, 700, 715])]
    assert len(_count(monkeypatch, detection.VIT_MODEL_FILE, boxes)[0]) == 1
    assert len(_count(monkeypatch, "yolov8s.pt", boxes)[0]) == 0


def test_vit_model_keeps_overlapping_vehicles_but_not_double_boxes(monkeypatch):
    queue = [_Box(2, 0.9, [400, 300, 500, 400]), _Box(2, 0.8, [440, 300, 540, 400])]  # overlap 0.43
    double = [_Box(2, 0.9, [400, 300, 500, 400]), _Box(7, 0.8, [405, 300, 505, 400])]
    assert len(_count(monkeypatch, detection.VIT_MODEL_FILE, queue)[0]) == 2
    assert len(_count(monkeypatch, detection.VIT_MODEL_FILE, double)[0]) == 1


def test_vit_model_never_counts_people_and_ignores_unsure_boxes(monkeypatch):
    boxes = [_Box(0, 0.9, [400, 300, 440, 400]), _Box(2, 0.10, [600, 300, 700, 400])]
    found, conf = _count(monkeypatch, detection.VIT_MODEL_FILE, boxes)
    assert found == [] and conf == detection.VIT_CONFIDENCE
