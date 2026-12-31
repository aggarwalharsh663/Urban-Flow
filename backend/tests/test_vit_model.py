# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""The VIT simulation model is used only where it was measured to be better."""
from pathlib import Path

import numpy as np
import pytest

from security_config import KNOWN_MODEL_HASHES, verify_model_integrity
from services import detection, video_tracker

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


def test_normal_app_uses_the_india_model(monkeypatch):
    monkeypatch.delenv("YOLO_MODEL_PATH", raising=False)
    assert detection.MODEL_FILES[:3] == (detection.STAGE1_MODEL_FILE, detection.INDIA_MODEL_FILE, "yolov8s.pt")
    assert detection.VIT_MODEL_FILE not in detection.MODEL_FILES


@pytest.mark.parametrize("name", [detection.VIT_MODEL_FILE, detection.INDIA_MODEL_FILE])
def test_our_models_match_their_pinned_hash(name):
    path = BACKEND / name
    if not path.is_file():
        pytest.skip("model not installed")
    assert name in KNOWN_MODEL_HASHES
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


# --- the India model: its motorcycle boxes include the rider ---
def test_india_model_uses_the_settings_it_was_measured_with(monkeypatch):
    found, conf = _count(monkeypatch, detection.INDIA_MODEL_FILE, [_Box(2, 0.20, [600, 300, 700, 400])])
    assert found == [] and conf == detection.INDIA_CONFIDENCE
    queue = [_Box(3, 0.9, [400, 300, 500, 400]), _Box(3, 0.8, [440, 300, 540, 400])]  # overlap 0.43
    double = [_Box(3, 0.9, [400, 300, 500, 400]), _Box(2, 0.8, [405, 300, 505, 400])]
    assert len(_count(monkeypatch, detection.INDIA_MODEL_FILE, queue)[0]) == 2
    assert len(_count(monkeypatch, "yolov8s.pt", queue)[0]) == 1
    assert len(_count(monkeypatch, detection.INDIA_MODEL_FILE, double)[0]) == 1


def test_a_bike_with_its_rider_counts_in_a_split_screen(monkeypatch):
    monkeypatch.setattr(detection, "_is_quad_cctv_grid", lambda frame: True)
    boxes = [_Box(0, 0.9, [300, 250, 350, 310]), _Box(3, 0.9, [300, 250, 350, 340]), _Box(0, 0.9, [200, 250, 240, 340])]
    for name, bikes in ((detection.INDIA_MODEL_FILE, 1), ("yolov8s.pt", 0)):
        monkeypatch.setattr(detection, "_available_model_path", lambda name=name: Path(name))
        found, people, _ = detection._detect_candidates(np.zeros((720, 1280, 3), np.uint8), model=_Model(boxes))
        assert [f["class"] for f in found] == ["motorcycle"] * bikes and people == 2


def test_videos_use_the_same_overlap_limits(monkeypatch):
    first, second = ({"box": b, "class": "motorcycle"} for b in ([400, 300, 500, 400], [440, 300, 540, 400]))
    for name, same in ((detection.INDIA_MODEL_FILE, False), ("yolov8s.pt", True)):
        monkeypatch.setattr(detection, "_available_model_path", lambda name=name: Path(name))
        assert video_tracker._is_same_vehicle(first, second, detection.overlap_limits(_Model([]))) is same
