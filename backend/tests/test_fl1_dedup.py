# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
"""FL-1: cfdfbcb lost the rule that keeps a motorcycle apart from the car behind it, and it began to count one vehicle
twice if the model names it differently from frame to frame. Rule for one frame: see also test_uf19_counting.py."""

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from services import video_tracker
from services.video_tracker import CameraGeometry, CentroidIoUTracker, _is_same_vehicle

BIKE, CAR, FRAMES = "motorcycle", "car", 12


def v(x, y, w, h, kind, confidence=0.8):
    return {"box": [x, y, x + w, y + h], "class": kind, "confidence": confidence}


def one_of_each(frame):
    kept = []
    for cand in sorted((dict(d) for d in frame), key=lambda d: -d["confidence"]):
        if not any(_is_same_vehicle(cand, prev) for prev in kept):
            kept.append(cand)
    return kept


def track(frames, seconds=0.5):
    tracker = CentroidIoUTracker(max_disappeared=5, geometry=CameraGeometry(filters_enabled=False))
    tracker.zone = np.array([[0, 200], [640, 200], [640, 480], [0, 480]], np.int32)
    tracker.zone_source = "configured"
    ids = []
    for i, frame in enumerate(frames):
        kept = one_of_each(frame)
        tracker.update(kept, i * seconds, (480, 640))
        ids.append({d["class"]: d["_track_id"] for d in kept})
    return tracker.get_summary(len(frames) * seconds)["unique_vehicles"], ids


STILL_CAR = v(220, 250, 200, 170, CAR, 0.9)
BIKE_IN_FRONT = v(280, 310, 60, 105, BIKE)


@pytest.mark.parametrize("names", [
    [BIKE, CAR] * 6,
    [CAR, BIKE] * 6,
    [BIKE] * 5 + [CAR] * 3 + [BIKE] * 4,
    [BIKE] * 5 + [CAR] + [BIKE] * 6,
    [CAR] * 6 + [BIKE] * 6,
], ids=["in-turn", "in-turn-car-first", "three-frames", "one-frame", "second-half"])
@pytest.mark.parametrize("step", [0, 4, 24], ids=["waiting", "slow", "fast"])
def test_one_vehicle_with_two_names_is_counted_once(names, step):
    count, ids = track([[v(300, 200 + step * i, 60, 100, kind)] for i, kind in enumerate(names[:11])])
    assert count == 1 and {t for frame in ids for t in frame.values()} == {1}


def test_a_motorcycle_in_front_of_a_car_stays_its_own_vehicle_in_every_frame():
    count, ids = track([[STILL_CAR, BIKE_IN_FRONT]] * FRAMES)
    assert count == 2 and all(frame == ids[0] and len(set(frame.values())) == 2 for frame in ids)


def test_a_motorcycle_that_rides_past_a_car_keeps_its_number():
    count, ids = track([[STILL_CAR, v(100 + 30 * i, 310, 60, 105, BIKE)] for i in range(FRAMES)])
    assert count == 2 and all(frame == ids[0] for frame in ids)


def test_one_wrong_name_does_not_mix_two_vehicles():
    frames = [[dict(STILL_CAR, **{"class": BIKE if i == 4 else CAR}), dict(BIKE_IN_FRONT, **{"class": CAR if i == 7 else BIKE})]
              for i in range(FRAMES)]
    # Two cars in one place are one car, so the motorcycle is hidden in frame 7. It gets its old number back.
    assert track(frames)[0] == 2


@pytest.mark.parametrize("second", [v(335, 312, 60, 105, BIKE, 0.7), v(345, 250, 180, 170, CAR, 0.7)], ids=["motorcycle", "car"])
def test_vehicles_side_by_side_stay_two(second):
    first = BIKE_IN_FRONT if second["class"] == BIKE else v(160, 250, 180, 170, CAR, 0.9)
    assert track([[first, second]] * FRAMES)[0] == 2


def test_a_motorcycle_that_takes_the_place_of_a_car_is_a_second_vehicle():
    assert track([[STILL_CAR]] * 6 + [[v(290, 310, 60, 105, BIKE)]] * 6)[0] == 2


def test_two_boxes_around_one_car_are_one_car():
    assert track([[STILL_CAR, v(224, 252, 194, 166, CAR, 0.5), v(222, 251, 196, 168, "truck", 0.4)]] * FRAMES)[0] == 1


def test_a_vehicle_that_is_hidden_for_a_moment_is_counted_once():
    assert track([[STILL_CAR] if i not in (4, 5) else [] for i in range(FRAMES)])[0] == 1


@pytest.mark.parametrize("overlap, same", [(0.0, False), (0.6, False), (0.61, True)])
def test_limit_for_a_different_name(overlap, same):
    old = SimpleNamespace(box=[0, 0, 100, 100])
    assert video_tracker._compatible_shapes(old, [0, 0, 100, 100], CAR, BIKE, overlap=overlap) is same
    assert video_tracker._compatible_shapes(old, [0, 0, 20, 20], CAR, BIKE, overlap=1.0) is False  # the size still counts


class Boxes:
    names = {2: CAR, 3: BIKE}

    def __init__(self, *found):
        self.boxes = [SimpleNamespace(cls=np.array([c]), conf=np.array([p]), xyxy=[np.array(b, float)]) for c, p, b in found]


@pytest.fixture()
def clip(monkeypatch, tmp_path):
    """Analyses a real video file. The model sees a car and a motorcycle whose name changes in every second frame."""
    path = tmp_path / "road.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 480))
    rng = np.random.default_rng(1)
    for _ in range(60):
        out.write(rng.integers(0, 255, (480, 640, 3), np.uint8))
    out.release()
    seen = {"n": 0}

    def predict(frames, **_):
        answers = []
        for _ in frames:
            seen["n"] += 1
            answers.append(Boxes((2, 0.9, [20, 250, 220, 420]), (2 + seen["n"] % 2, 0.8, [400, 310, 460, 415])))
        return answers

    monkeypatch.setattr(video_tracker, "_get_model", lambda: SimpleNamespace(predict=predict))
    monkeypatch.setattr(video_tracker, "_RESULT_CACHE_ON", False)
    monkeypatch.setattr(video_tracker, "load_camera_geometry", lambda *a, **k: CameraGeometry(
        approach_zone=((0.0, 0.4), (1.0, 0.4), (1.0, 1.0), (0.0, 1.0)), auto_detect_stop_line=False))
    return path


def test_the_next_video_starts_from_zero(clip, tmp_path):
    results = [video_tracker.analyse_directional_video_clip(clip, "North", tmp_path) for _ in range(3)]
    assert [r["effective_demand"] for r in results] == [2, 2, 2]
    assert [r["metrics"]["unique_vehicles"] for r in results] == [2, 2, 2]


def test_four_videos_at_the_same_time_keep_their_own_vehicles(clip, tmp_path):
    result = video_tracker.analyse_multi_directional_videos(dict.fromkeys(video_tracker.DIRECTIONS, clip), tmp_path)
    assert result["counts"] == dict.fromkeys(video_tracker.DIRECTIONS, 2) and result["total_count"] == 8
