# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
"""Counting only vehicles behind the stop line (zebra crossing) of each approach camera."""

from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from services import video_tracker
from services.stop_line import detect_stop_line, point_in_zone, resolve_counting_zone, zone_from_stop_line
from services.video_tracker import CameraGeometry, CentroidIoUTracker, load_camera_geometry

W, H = 1280, 720


def _det(cx, bottom, w=90, h=70, conf=0.8, cls="car"):
    return {"box": [int(cx - w / 2), int(bottom - h), int(cx + w / 2), int(bottom)], "class": cls, "confidence": conf}


def _run(frames_dets, zone):
    tr = CentroidIoUTracker(max_disappeared=4)
    tr.zone = zone
    tr.zone_source = "test"
    for i, dets in enumerate(frames_dets):
        tr.update(dets, i * 0.5, (H, W))
    return tr.get_summary(len(frames_dets) * 0.5)


def test_counts_only_vehicles_behind_stop_line():
    zone = zone_from_stop_line(0.0, 360.0, W, H)  # stop line half way down
    frames = []
    for i in range(12):
        dets = []
        # three queued vehicles behind the line; they discharge (move up) from frame 6
        for k, cx in enumerate((300, 500, 700)):
            y = 520 + 40 * k - max(0, i - 5) * 45
            dets.append(_det(cx, y))
        # two vehicles already past the zebra / far side of the junction, driving away
        dets.append(_det(450, 300 - 10 * i, 50, 40))
        dets.append(_det(820, 250 - 8 * i, 50, 40))
        # cross traffic moving sideways inside the junction box
        dets.append(_det(100 + 90 * i, 320, 80, 50))
        # oncoming vehicle on the opposite carriageway, driving towards the camera through the zone
        dets.append(_det(1150, 380 + 30 * i, 80, 60))
        frames.append(dets)
    summary = _run(frames, zone)
    assert summary["unique_vehicles"] == 3
    assert summary["effective_demand"] == 3
    assert summary["peak_queue"] == 3
    assert summary["counting_zone"] == "test"


def test_arrivals_behind_stop_line_are_counted_once():
    zone = zone_from_stop_line(0.0, 360.0, W, H)
    frames = []
    for i in range(14):
        dets = [_det(400, 700 - 30 * i)]  # one car drives up from the bottom edge and through the line
        if i >= 6:
            dets.append(_det(800, 710 - 30 * (i - 6)))  # a second car arrives later
        frames.append(dets)
    assert _run(frames, zone)["unique_vehicles"] == 2


def test_queue_not_inflated_by_new_tracks():
    zone = zone_from_stop_line(0.0, 360.0, W, H)
    frames = [[_det(300 + 0 * i, 500), _det(600, 520)] + ([_det(900, 700 - 40 * i)] if i > 2 else []) for i in range(8)]
    s = _run(frames, zone)
    assert s["peak_queue"] == 2  # the moving arrival is not part of the standing queue


def test_configured_polygon_excludes_opposite_carriageway(tmp_path, monkeypatch):
    cfg = tmp_path / "geo.json"
    cfg.write_text(json.dumps({"North": {"approach_zone": [[0, 0.5], [0.6, 0.5], [0.6, 1], [0, 1]]}}), encoding="utf-8")
    monkeypatch.setenv("URBANFLOW_CAMERA_GEOMETRY", str(cfg))
    geo = load_camera_geometry("North")
    assert geo.approach_zone == [[0, 0.5], [0.6, 0.5], [0.6, 1], [0, 1]]
    zone, src = resolve_counting_zone(geo, [], W, H)
    assert src == "configured"
    assert point_in_zone(zone, 300, 600)
    assert not point_in_zone(zone, 1000, 600)  # right of the median
    assert not point_in_zone(zone, 300, 300)  # beyond the stop line
    # stationary parked vehicle on the far side is ignored even though it never moves
    frames = [[_det(300, 600), _det(1000, 600)] for _ in range(8)]
    assert _run(frames, zone)["unique_vehicles"] == 1


def _zebra_scene(stop_y=400):
    img = np.full((H, W, 3), 95, np.uint8)
    cv2.rectangle(img, (0, 0), (W, 180), (200, 170, 140), -1)  # buildings / sky
    for x in range(120, 1180, 70):  # near zebra crossing
        cv2.rectangle(img, (x, stop_y - 45), (x + 32, stop_y), (235, 235, 235), -1)
    for x in range(300, 900, 30):  # small far crossing near the horizon
        cv2.rectangle(img, (x, 205), (x + 12, 214), (230, 230, 230), -1)
    return img


def test_zebra_crossing_found_automatically():
    frames = [_zebra_scene() for _ in range(4)]
    found = detect_stop_line(frames)
    assert found is not None
    slope, intercept = found["bottom"]
    assert abs(slope * W / 2 + intercept - 400) < 12  # near edge of the near crossing, not the far one
    zone, src = resolve_counting_zone(CameraGeometry(), frames, W, H)
    assert src == "auto-zebra"
    assert point_in_zone(zone, 640, 600) and not point_in_zone(zone, 640, 300)


def test_fallback_line_when_no_zebra_visible():
    plain = [np.full((H, W, 3), 90, np.uint8)] * 3
    zone, src = resolve_counting_zone(CameraGeometry(stop_line_y=0.5), plain, W, H)
    assert src == "fallback"
    assert point_in_zone(zone, 640, 500) and not point_in_zone(zone, 640, 300)
    # Must cover only the monitored approach side (left of median_x=0.60), excluding opposite carriageway
    assert not point_in_zone(zone, 1000, 500)


def test_zone_covers_only_configured_approach_side():
    plain = [np.full((H, W, 3), 90, np.uint8)] * 3
    left_zone, _ = resolve_counting_zone(CameraGeometry(median_x=0.55, approach_side="left"), plain, W, H)
    assert point_in_zone(left_zone, 400, 550)
    assert not point_in_zone(left_zone, 900, 550)

    right_zone, _ = resolve_counting_zone(CameraGeometry(median_x=0.55, approach_side="right"), plain, W, H)
    assert point_in_zone(right_zone, 900, 550)
    assert not point_in_zone(right_zone, 400, 550)


def test_sample_camera_config_is_valid():
    path = video_tracker.Path(video_tracker.__file__).resolve().parents[1] / "camera_geometry.json"
    if not path.is_file():
        return
    raw = json.loads(path.read_text(encoding="utf-8"))
    for d in ("North", "South", "East", "West"):
        if d in raw and raw[d].get("approach_zone"):
            zone = raw[d]["approach_zone"]
            assert len(zone) >= 3 and all(0 <= x <= 1 and 0 <= y <= 1 for x, y in zone)


@pytest.mark.parametrize("length, searched", [(40, 16), (5, 5)])
def test_the_whole_clip_is_searched_for_the_crossing(monkeypatch, tmp_path, length, searched):
    """Traffic hides the crossing in some pictures, so 16 from the whole clip are searched, not only 6."""
    class Found(Exception):
        pass

    def stop(_geometry, frames, *_size):
        raise Found([int(f.mean()) for f in frames])

    clip = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10 if length > 20 else 2, (640, 360))
    for i in range(length):
        writer.write(np.full((360, 640, 3), 20 + 5 * i, np.uint8))
    writer.release()
    monkeypatch.setattr(video_tracker, "_get_model", lambda: None)
    monkeypatch.setattr(video_tracker, "resolve_counting_zone", stop)
    geometry = video_tracker.CameraGeometry(approach_zone=None, auto_detect_stop_line=True)
    with pytest.raises(Found) as found:
        video_tracker.analyse_directional_video_clip(clip, "North", tmp_path, geometry=geometry)
    shades = found.value.args[0]
    assert len(shades) == searched and shades == sorted(shades)
    assert shades[0] < 25 and shades[-1] > 20 + 5 * (length - 1) - 5, "not from the whole clip"
