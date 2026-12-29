# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""The desktop app offers the VIT campus and the camera areas with the same rules as the web version."""

import json
import uuid

import cv2
import numpy as np
import pytest

import ipc_worker
import main
from services import video_tracker

APPROACH = {"from_deg": 0, "vehicles": 3, "stopped": 2, "wait_seconds": 9}
JUNCTION = {"id": "J1", "name": "Gate", "current": 0, "elapsed": 30, "approaches": [APPROACH, {**APPROACH, "from_deg": 180}]}


@pytest.fixture
def picture(tmp_path, monkeypatch):
    monkeypatch.setattr(ipc_worker, "APPROVED_SOURCE_DIRS", (tmp_path,), raising=False)
    path = tmp_path / f"{uuid.uuid4()}.jpg"
    cv2.imwrite(str(path), np.random.default_rng(1).integers(0, 255, (240, 320, 3), np.uint8))
    return str(path)


def test_a_faulty_camera_puts_its_junction_on_fixed_timings(picture):
    session = uuid.uuid4().hex
    control = lambda: ipc_worker.handle_vit_control({"session": session, "junctions": [JUNCTION]})["commands"][0]["mode"]  # noqa: E731
    check = {"session": session, "camera": "J1:0"}
    assert ipc_worker.handle_camera_check({**check, "frame_time": "1", "file_path": picture})["fault"] is None and control() == "adaptive"
    assert [ipc_worker.handle_camera_check(check)["fault"] for _ in range(2)] == [None, "offline"] and control() == "fixed"


def test_wrong_input_is_refused(picture):
    for handler, data in (
        (ipc_worker.handle_vit_control, {"junctions": [{**JUNCTION, "current": 7}]}),
        (ipc_worker.handle_camera_check, {"session": "a b", "camera": "J1:0"}),
        (ipc_worker.handle_camera_check, {"session": "a", "camera": "J1:0", "file_path": "C:/Windows/win.ini"}),
        (ipc_worker.handle_camera_count, {"zone": "[[0,0]]", "file_path": picture}),
        (ipc_worker.handle_camera_count, {"file_path": picture}),
        (ipc_worker.handle_save_camera_zone, {"direction": "../x", "points": None}),
        (ipc_worker.handle_save_camera_zone, {"direction": "North", "points": [[0, 0], [9, 9], [1, 1]]}),
    ):
        with pytest.raises((ValueError, PermissionError)):
            handler(data)


def test_a_camera_area_is_saved(tmp_path, monkeypatch):
    path = tmp_path / "camera_geometry.json"
    path.write_text(json.dumps({"default": {"stop_line_y": 0.4}}))
    monkeypatch.setattr(video_tracker, "_geometry_config_path", lambda: path)
    area = [[0, 0], [1, 0], [1, 1]]
    saved = ipc_worker.handle_save_camera_zone({"direction": "East", "points": area})["zones"]
    assert [list(p) for p in saved["East"]] == area and saved["North"] is None
    assert ipc_worker.handle_save_camera_zone({"direction": "East", "points": None})["zones"]["East"] is None


def test_the_campus_is_not_held_up_by_a_video():
    """Everything else waits in one queue behind the running analysis."""
    source = (main.VIT_SIM_DIR.parent / "backend/ipc_worker.py").read_text(encoding="utf-8")
    fast = source.split("FAST_ACTIONS = {")[1].split("}")[0]
    assert '"vit-control"' in fast and '"camera-check"' in fast


def test_the_simulation_has_the_same_rules():
    text = (main.VIT_SIM_DIR.parent / "frontend/electron/main.cjs").read_text(encoding="utf-8")
    for rule in main._build_vit_sim_csp().split("; "):
        if not rule.startswith(("script-src", "frame-ancestors")):
            assert all(part in text for part in rule.split()), rule
