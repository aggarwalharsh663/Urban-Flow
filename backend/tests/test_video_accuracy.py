# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Regression tests for video-analysis accuracy fixes:
1. single-video uploads are analysed over the whole clip with tracking
2. COCO "cell phone" detections are not counted as vehicles by street cameras
3. fast / occluded vehicles keep one identity (no double counting)
4. camera geometry is configurable
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from services import detection, video_tracker
from services.detection import ThreadSafeYOLO, get_inference_lock
from services.video_tracker import (
    CameraGeometry,
    CentroidIoUTracker,
    analyse_directional_video_clip,
    linear_assignment,
    load_camera_geometry,
)


# ----------------------------------------------------------------- fake model
class _Box:
    def __init__(self, cls_id, conf, xyxy):
        self.cls = np.array([cls_id], dtype=np.float32)
        self.conf = np.array([conf], dtype=np.float32)
        self.xyxy = np.array([xyxy], dtype=np.float32)


class _Result:
    names = {0: "person", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 67: "cell phone"}

    def __init__(self, boxes):
        self.boxes = boxes


class ColourBlobModel:
    """Detects solid green rectangles as cars and solid red rectangles as cell phones."""

    def __init__(self):
        self.calls = 0

    def _detect(self, frame):
        boxes = []
        for colour, cls_id in (((0, 255, 0), 2), ((0, 0, 255), 67)):
            mask = cv2.inRange(frame, np.array(colour) - 40, np.array(colour) + 40)
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in contours:
                x, y, w, h = cv2.boundingRect(c)
                if w * h > 100:
                    boxes.append(_Box(cls_id, 0.9, [x, y, x + w, y + h]))
        return _Result(boxes)

    def predict(self, source, **kwargs):
        self.calls += 1
        if isinstance(source, list):
            return [self._detect(f) for f in source]
        return [self._detect(source)]


def _write_video(path: Path, frames: list[np.ndarray], fps: float = 10.0) -> Path:
    h, w = frames[0].shape[:2]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for f in frames:
        writer.write(f)
    writer.release()
    return path


@pytest.fixture
def blob_model(monkeypatch):
    model = ColourBlobModel()
    safe = ThreadSafeYOLO(model, get_inference_lock())
    monkeypatch.setattr(detection, "_get_model", lambda: safe)
    monkeypatch.setattr(video_tracker, "_get_model", lambda: safe)
    return model


# ------------------------------------------------- 1. single video, whole clip
def test_single_video_counts_vehicle_absent_from_middle_frame(tmp_path, blob_model):
    """A car that drives through before the midpoint must still be counted."""
    frames = []
    for i in range(60):  # 6 s at 10 fps, 640x640 aerial view
        f = np.zeros((640, 640, 3), dtype=np.uint8)
        if i < 25:  # car only present in the first 2.5 s, moving down the North approach
            y = 40 + i * 6
            cv2.rectangle(f, (300, y), (340, y + 60), (0, 255, 0), -1)
        frames.append(f)
    video = _write_video(tmp_path / "junction.mp4", frames)

    result = detection.analyse_video(video, tmp_path)
    assert result["counts"]["North"] == 1
    assert result["total_count"] == 1
    assert result["video_metrics"]["sampled_frames"] > 5
    assert (tmp_path / result["annotated_filename"]).exists()
    assert blob_model.calls > 5  # many frames analysed, not one


def test_single_video_counts_each_vehicle_once(tmp_path, blob_model):
    frames = []
    for i in range(50):
        f = np.zeros((640, 640, 3), dtype=np.uint8)
        y = 400 + i * 4  # South approach, moving slowly
        cv2.rectangle(f, (300, min(y, 560)), (340, min(y, 560) + 60), (0, 255, 0), -1)
        frames.append(f)
    video = _write_video(tmp_path / "south.mp4", frames)
    result = detection.analyse_video(video, tmp_path)
    assert result["counts"]["South"] == 1
    assert result["total_count"] == 1


# ------------------------------------------------------- 2. cell phone class
def test_street_camera_ignores_cell_phone_class(tmp_path, blob_model):
    frames = []
    for i in range(30):  # 1280x720 street camera
        f = np.zeros((720, 1280, 3), dtype=np.uint8)
        cv2.rectangle(f, (300, 400 + i * 3), (380, 470 + i * 3), (0, 255, 0), -1)  # car
        cv2.rectangle(f, (500, 450), (540, 520), (0, 0, 255), -1)  # "cell phone"
        frames.append(f)
    video = _write_video(tmp_path / "street.mp4", frames)
    res = analyse_directional_video_clip(video, "North", tmp_path, sample_fps=2.0,
                                         geometry=CameraGeometry())
    labels = {d["class"] for d in res["detections"]}
    assert "cell phone" not in labels
    assert res["metrics"]["unique_vehicles"] == 1


def test_overhead_camera_maps_cell_phone_to_car(tmp_path, blob_model):
    frames = []
    for i in range(30):
        f = np.zeros((640, 640, 3), dtype=np.uint8)
        cv2.rectangle(f, (150, 300 + i * 3), (200, 360 + i * 3), (0, 0, 255), -1)
        frames.append(f)
    video = _write_video(tmp_path / "overhead.mp4", frames)
    res = analyse_directional_video_clip(video, "North", tmp_path, sample_fps=2.0,
                                         geometry=CameraGeometry(filters_enabled=False))
    assert res["metrics"]["unique_vehicles"] == 1
    assert all(d["class"] == "car" for d in res["detections"])


# --------------------------------------------- 3. identity / double counting
def _det(x, y, w=80, h=60):
    return {"box": [x, y, x + w, y + h], "class": "car", "confidence": 0.9}


def test_fast_vehicle_at_one_fps_keeps_identity():
    tracker = CentroidIoUTracker(geometry=CameraGeometry(filters_enabled=False))
    shape = (720, 1280)
    # 220 px per second sampled at 1 fps: beyond the old fixed 10%-of-width gate
    for t in range(5):
        tracker.update([_det(100 + 220 * t, 400)], float(t), shape)
    assert len(tracker.all_tracks()) == 1


def test_occluded_vehicle_is_revived_not_recounted():
    tracker = CentroidIoUTracker(max_disappeared=2, geometry=CameraGeometry(filters_enabled=False))
    shape = (720, 1280)
    tracker.update([_det(400, 300)], 0.0, shape)
    tracker.update([_det(400, 330)], 0.5, shape)
    for k in range(4):  # hidden behind a bus for 2 s
        tracker.update([], 1.0 + 0.5 * k, shape)
    tracker.update([_det(400, 450)], 3.0, shape)
    assert len(tracker.all_tracks()) == 1


def test_optimal_assignment_beats_greedy():
    costs = np.array([[0.1, 0.2], [0.15, 0.9]])
    # Greedy would take (0,0) then be forced into (1,1)=0.9; optimal is (0,1)+(1,0)=0.35
    pairs = sorted(linear_assignment(costs))
    assert pairs == [(0, 1), (1, 0)]


def test_dense_queue_no_id_swaps():
    tracker = CentroidIoUTracker(geometry=CameraGeometry(filters_enabled=False))
    shape = (720, 1280)
    expected_ids = None
    for t in range(6):
        dets = [_det(200 + 90 * i, 400 + 10 * t) for i in range(6)]
        tracker.update(dets, 0.5 * t, shape)
        current_ids = [d["_track_id"] for d in dets]
        if expected_ids is None:
            expected_ids = current_ids
        else:
            assert current_ids == expected_ids
    assert len(tracker.all_tracks()) == 6


# --------------------------------------------------- 4. configurable geometry
def test_camera_geometry_loaded_per_direction(tmp_path, monkeypatch):
    cfg = tmp_path / "geo.json"
    cfg.write_text(json.dumps({
        "default": {"median_x": 0.55},
        "East": {"median_x": 0.4, "approach_side": "right", "horizon_y": 0.2},
        "West": {"filters_enabled": False},
    }))
    monkeypatch.setenv("URBANFLOW_CAMERA_GEOMETRY", str(cfg))
    assert load_camera_geometry("North").median_x == 0.55
    east = load_camera_geometry("East")
    assert (east.median_x, east.approach_side, east.horizon_y) == (0.4, "right", 0.2)
    assert load_camera_geometry("West").filters_enabled is False


def test_invalid_geometry_file_falls_back_to_defaults(tmp_path, monkeypatch):
    cfg = tmp_path / "bad.json"
    cfg.write_text("{not json")
    monkeypatch.setenv("URBANFLOW_CAMERA_GEOMETRY", str(cfg))
    assert load_camera_geometry("North") == CameraGeometry()


def test_right_side_approach_is_counted_when_configured():
    tracker = CentroidIoUTracker(geometry=CameraGeometry(median_x=0.5, approach_side="right"))
    shape = (720, 1280)
    for t in range(3):  # vehicle on the right half queueing towards the camera
        tracker.update([_det(900, 400 + 30 * t)], 0.5 * t, shape)
    assert tracker.get_summary(5.0)["unique_vehicles"] == 1


def test_low_res_dark_clip_uses_full_imgsz_and_lower_conf(tmp_path, monkeypatch):
    """Low-res (480x270) dark clips must not clamp imgsz to 480 or drop persistent 0.14-0.24 detections."""
    captured = {}

    class SpyModel:
        def predict(self, source, **kwargs):
            captured["imgsz"] = kwargs.get("imgsz")
            captured["conf"] = kwargs.get("conf")
            captured["batch_shape"] = source[0].shape if isinstance(source, list) else source.shape
            # Return a persistent car at 0.18 confidence (scaled to 2x upscaled frame: 960x540)
            return [_Result([_Box(2, 0.18, [260, 260, 380, 380])]) for _ in source]

    safe = ThreadSafeYOLO(SpyModel(), get_inference_lock())
    monkeypatch.setattr(detection, "_get_model", lambda: safe)
    monkeypatch.setattr(video_tracker, "_get_model", lambda: safe)

    frames = [np.full((270, 480, 3), 40, dtype=np.uint8) for _ in range(30)]
    clip = _write_video(tmp_path / "sim_west.mp4", frames, fps=10.0)
    res = analyse_directional_video_clip(clip, "West", tmp_path)

    assert captured["imgsz"] == video_tracker.VIDEO_INFERENCE_IMGSZ
    assert captured["conf"] <= 0.15
    assert captured["batch_shape"] == (540, 960, 3)
    assert res["metrics"]["unique_vehicles"] >= 1
