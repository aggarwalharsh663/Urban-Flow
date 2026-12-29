# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
"""UF-19: each vehicle counts once, for the approach it came from, and no vehicle is lost next to another one."""
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from services import detection, planning, video_tracker
from services.video_tracker import _is_clip_result, _is_same_vehicle

W, H = 640, 480
NONE = dict.fromkeys(("North", "South", "East", "West"), 0)


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    path = tmp_path_factory.mktemp("uf19") / "road.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (W, H))
    for _ in range(60):
        writer.write(np.full((H, W, 3), 90, np.uint8))
    writer.release()
    return path


def vehicle(x, y, kind="car", confidence=0.9, size=(60, 40)):
    box = [int(x - size[0] / 2), int(y - size[1] / 2), int(x + size[0] / 2), int(y + size[1] / 2)]
    return {"box": box, "class": kind, "confidence": confidence, "direction": detection.assign_direction(box, W, H)}


@pytest.fixture()
def count(monkeypatch, video, tmp_path):
    """Runs the real whole-junction analysis. Only the model is replaced by a list of vehicles per frame."""
    def run(frames):
        shots = iter(frames)
        monkeypatch.setattr(detection, "_get_model", lambda: None)
        monkeypatch.setattr(detection, "_detect_candidates", lambda *a, **k: (next(shots, []), 0, False))
        return video_tracker.analyse_junction_video(video, tmp_path)
    return run


# --- Whole-junction video ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", [
    pytest.param([(320, 60 + 20 * i) for i in range(18)], id="straight"),
    pytest.param([(320 + max(0, i - 8) * 25, 60 + 20 * min(i, 8)) for i in range(18)], id="turning"),
])
def test_a_vehicle_that_drives_through_counts_once(count, path):
    result = count([[vehicle(x, y)] for x, y in path])
    assert result["counts"] == {**NONE, "North": 1}
    assert result["total_count"] == result["video_metrics"]["tracked_vehicles"] == 1


def test_vehicles_from_all_sides_keep_their_approach(count):
    """Two from the north and one from the south pass each other: three vehicles, not six."""
    frames = [[vehicle(280, 60 + 18 * i), vehicle(200, 40 + 18 * i), vehicle(400, 430 - 18 * i)] for i in range(18)]
    assert count(frames)["counts"] == {**NONE, "North": 2, "South": 1}


def test_a_waiting_queue_is_counted_completely(count):
    queue = [vehicle(100 + 90 * i, 60) for i in range(3)]
    result = count([[dict(v) for v in queue] for _ in range(18)])
    assert result["total_count"] == 3
    assert result["video_metrics"]["peak_visible_per_direction"]["North"] == result["counts"]["North"]


def test_never_fewer_than_visible_at_the_same_moment(count):
    """Weak single sightings are noise for the tracker, but five vehicles in one picture stay five vehicles."""
    result = count([[]] * 5 + [[vehicle(220 + 50 * i, 50, confidence=0.3, size=(30, 30)) for i in range(5)]])
    assert result["counts"] == {**NONE, "North": 5}


def test_a_short_gap_does_not_count_a_vehicle_twice(count):
    assert count([[vehicle(320, 100)] if i not in (6, 7) else [] for i in range(18)])["total_count"] == 1


def test_no_vehicles_and_the_highest_possible_number(count, monkeypatch):
    assert count([])["counts"] == NONE
    monkeypatch.setattr(video_tracker, "MAX_VEHICLE_COUNT", 2)
    result = count([[vehicle(100 + 90 * i, 60) for i in range(5)] for _ in range(18)])
    assert result["counts"]["North"] == 2 and result["total_count"] == sum(result["counts"].values())


def test_the_report_gets_the_same_counts(count):
    result = count([[vehicle(320, 60 + 20 * i)] for i in range(18)])
    report = planning.create_signal_plan(result["counts"], source="video", detection_count=result["total_count"])
    assert report["total_vehicle_count"] == report["model_detection_count"] == 1


def test_the_controller_gets_the_same_counts(count):
    traffic_input = pytest.importorskip("services.traffic_input", reason="not part of the VIT demo")
    result = count([[vehicle(320, 60 + 20 * i)] for i in range(18)])
    bundle = traffic_input.TrafficInputManager().ingest_camera_analysis(junction_id="INT_B", analysis_result=result)
    assert {k: v["vehicle_count"] for k, v in bundle["approaches"].items()} == {
        "NORTH": 1, "SOUTH": 0, "EAST": 0, "WEST": 0}


# --- Two vehicles close together ----------------------------------------------------------------------------------
CAR = {"box": [100, 100, 300, 260], "class": "car"}


def test_motorcycle_next_to_car_is_not_dropped_as_duplicate():
    """This test and its rule were in the project (07fc66f) and got lost in cfdfbcb."""
    bike = {"box": [150, 160, 215, 255], "class": "motorcycle"}
    assert not _is_same_vehicle(bike, CAR) and not _is_same_vehicle(CAR, bike)
    assert _is_same_vehicle({"box": [105, 102, 298, 258], "class": "car"}, CAR)


@pytest.mark.parametrize("box, kind, same", [
    ([100, 100, 300, 260], "motorcycle", True),   # one vehicle with two names
    ([100, 100, 300, 197], "motorcycle", True),   # 61 % the same
    ([100, 100, 300, 195], "motorcycle", False),  # 59 % the same
    ([100, 100, 300, 260], "truck", True),
    ([150, 160, 215, 255], "bus", True),          # a second box inside a car is no second car
    ([400, 100, 500, 200], "car", False),
    ([100, 100, 100, 100], "motorcycle", False),  # an empty box
])
def test_limits_of_the_same_vehicle_rule(box, kind, same):
    assert _is_same_vehicle({"box": box, "class": kind}, CAR) is same


class Boxes:
    """The answer of the model: a car, and a motorcycle in front of it."""
    names = {2: "car", 3: "motorcycle"}

    def __init__(self, *found):
        self.boxes = [
            SimpleNamespace(cls=np.array([c]), conf=np.array([p]), xyxy=[np.array(b, float)]) for c, p, b in found
        ]


@pytest.fixture()
def clip(monkeypatch, video, tmp_path):
    monkeypatch.setattr(video_tracker, "_get_model", lambda: SimpleNamespace(
        predict=lambda frames, **k: [Boxes((2, 0.9, [220, 250, 420, 420]), (3, 0.8, [280, 310, 340, 415])) for _ in frames]))
    monkeypatch.setattr(video_tracker, "_RESULT_CACHE_ON", True)
    monkeypatch.setenv("URBANFLOW_RESULT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(video_tracker, "load_camera_geometry", lambda *a, **k: video_tracker.CameraGeometry(
        approach_zone=((0.0, 0.4), (1.0, 0.4), (1.0, 1.0), (0.0, 1.0)), auto_detect_stop_line=False))
    return lambda direction="North": video_tracker.analyse_directional_video_clip(video, direction, tmp_path)


def test_motorcycle_in_front_of_a_car_is_counted_in_a_road_video(clip):
    result = clip()
    assert result["effective_demand"] == result["metrics"]["unique_vehicles"] == 2
    assert sorted(d["class"] for d in result["detections"]) == ["car", "motorcycle"]


def test_four_videos_at_the_same_time_do_not_mix_their_counts(clip, video, tmp_path):
    result = video_tracker.analyse_multi_directional_videos({d: video for d in NONE}, tmp_path)
    assert result["counts"] == dict.fromkeys(NONE, 2) and result["total_count"] == 8
    assert {d: m["unique_vehicles"] for d, m in result["directional_metrics"].items()} == result["counts"]


# --- Stored results -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("change", [
    lambda r: {},
    lambda r: [],
    lambda r: {**r, "effective_demand": 900},
    lambda r: {**r, "effective_demand": -1, "metrics": {**r["metrics"], "unique_vehicles": -1}},
    lambda r: {**r, "effective_demand": 10**9, "metrics": {**r["metrics"], "unique_vehicles": 10**9}},
    lambda r: {**r, "effective_demand": True, "metrics": {**r["metrics"], "unique_vehicles": True}},
    lambda r: {**r, "direction": "South"},
    lambda r: {**r, "detections": None},
], ids=["empty", "list", "other-number", "negative", "too-high", "bool", "other-road", "no-detections"])
def test_a_damaged_cache_entry_is_analysed_again(clip, tmp_path, change):
    good = clip()
    entry = next((tmp_path / "cache").glob("*.json"))
    entry.write_text(json.dumps(change(good)), encoding="utf-8")
    assert clip()["effective_demand"] == 2
    assert _is_clip_result(json.loads(entry.read_text(encoding="utf-8")), "North"), "the entry was not repaired"


def test_the_same_video_gives_the_same_count_from_the_cache(clip):
    results, threads = [], [threading.Thread(target=lambda: results.append(clip())) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert [r["effective_demand"] for r in results] == [2] * 4 and results[0]["metrics"] == clip()["metrics"]


# --- a camera on the traffic light: the first waiting vehicle stands at the bottom edge of the picture ---
def _count_in_area(boxes, zone):
    tracker = video_tracker.CentroidIoUTracker(geometry=video_tracker.CameraGeometry(filters_enabled=False))
    tracker.zone, tracker.zone_source = np.array(zone, np.float32), "configured"
    for second, box in enumerate(boxes):
        tracker.update([{"box": list(box), "class": "car", "confidence": 0.9}] if box else [], second / 2, (720, 1280))
    return tracker.get_summary(len(boxes) / 2)["effective_demand"]


FROM_THE_LIGHT = [[600, 100], [700, 100], [900, 720], [400, 720]]


def test_the_first_waiting_vehicle_at_the_bottom_edge_counts():
    assert _count_in_area([(580, 440, 700, 710)] * 6, FROM_THE_LIGHT) == 1


def test_a_vehicle_at_a_real_border_of_the_area_still_does_not_count():
    assert _count_in_area([(580, 40, 700, 110)] * 6, FROM_THE_LIGHT) == 0
    higher = [[600, 100], [700, 100], [900, 600], [400, 600]]  # this area ends before the picture does
    assert _count_in_area([(580, 440, 700, 590)] * 6, higher) == 0


def test_a_vehicle_cut_off_while_driving_in_keeps_the_old_rule():
    assert _count_in_area([(560, 650, 680, 719), (660, 600, 790, 719), None, None, None, None], FROM_THE_LIGHT) == 0
