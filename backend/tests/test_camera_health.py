# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import json

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import main
from security_config import get_or_create_api_token
from services import detection
from services.camera_health import CameraMonitor, assess_frame, split_by_zone
from services.video_tracker import load_camera_geometry
from services.vit_controller import MAX_EMERGENCY_HOLD, control_junction, control_network


def road_picture(size=(1280, 720)):
    rng = np.random.default_rng(3)
    frame = np.full((720, 1280, 3), 110, np.uint8)
    for _ in range(140):
        x, y = int(rng.integers(0, 1200)), int(rng.integers(0, 660))
        cv2.rectangle(frame, (x, y), (x + int(rng.integers(20, 90)), y + int(rng.integers(20, 60))), rng.integers(0, 255, 3).tolist(), -1)
    return cv2.resize(frame, size, interpolation=cv2.INTER_AREA)


def jpg(frame):
    return cv2.imencode(".jpg", frame)[1].tobytes()


@pytest.mark.parametrize("size", [(1280, 720), (480, 270)])
def test_clear_picture_is_trusted_and_faults_are_named(size):
    frame = road_picture(size)
    assert assess_frame(frame)["status"] == "ok"
    assert assess_frame(cv2.GaussianBlur(frame, (0, 0), size[0] / 32))["status"] == "blurred"
    assert assess_frame(np.full_like(frame, 3))["status"] == "dark"
    assert assess_frame(np.full_like(frame, 50))["status"] == "blocked"
    ramp = np.repeat(np.linspace(38, 52, size[0], dtype=np.uint8)[None, :, None], size[1], 0).repeat(3, 2)
    assert assess_frame(ramp)["status"] == "blocked"


def test_one_bad_picture_is_no_fault_and_repair_must_be_proven():
    monitor = CameraMonitor()
    seen = [monitor.record("s", "J1:0", status)["fault"] for status in ["ok", "dark", "ok", "dark", "dark", "ok", "ok", "dark", "ok", "ok", "ok"]]
    assert seen == [None] * 4 + ["dark"] * 6 + [None]


def test_repeated_picture_is_frozen_and_new_session_starts_clean():
    monitor = CameraMonitor()
    assert [monitor.record("s", "J1:0", "ok", t)["fault"] for t in (1.0, 1.0, 1.0)] == [None, None, "frozen"]
    assert monitor.snapshot("s")[0]["problem"] == "picture is frozen"
    assert monitor.snapshot("other") == []
    assert monitor.snapshot("s")[0]["fault"] == "frozen"  # a second tab does not wipe the first
    for i in range(20):
        monitor.snapshot(f"tab{i}")
    assert monitor.snapshot("s") == []  # old tabs are forgotten


def test_only_vehicles_on_the_marked_road_count():
    zone = [[0.3, 0.2], [0.7, 0.2], [0.7, 1.0], [0.3, 1.0]]
    on_road = {"class": "car", "box": [450, 300, 550, 400]}
    parked = {"class": "car", "box": [100, 300, 200, 400]}
    other_side = {"class": "bus", "box": [800, 300, 950, 450]}
    inside, outside = split_by_zone([on_road, parked, other_side], zone, 1000, 700)
    assert inside == [on_road] and outside == [parked, other_side]


def approach(from_deg, **extra):
    return {"from_deg": from_deg, "vehicles": 4, "stopped": 2, "wait_seconds": 5, "emergency": False, **extra}


def junction(jid="J1", **extra):
    return {"id": jid, "name": "Gate", "current": 0, "elapsed": 10, "approaches": [approach(0), approach(90), approach(180)], **extra}


def test_faulty_camera_puts_only_its_own_junction_on_fixed_timings():
    cameras = [{"camera": "J1:1", "fault": "dark", "problem": "picture is too dark"}, {"camera": "J2:0", "fault": None, "problem": None}, {"camera": "J2:7", "fault": "dark", "problem": "x"}]
    first, second = control_network([junction("J1"), junction("J2")], cameras)
    assert first["mode"] == "fixed" and "East camera, picture is too dark" in first["reason"]
    assert second["mode"] == "adaptive"


def test_nearest_ambulance_first_and_it_cannot_block_for_ever():
    roads = [approach(0, emergency=True, emergency_m=150), approach(90, emergency=True, emergency_m=20), approach(180)]
    assert control_junction(junction(approaches=roads))["approach"] == 1
    stuck = [approach(0, emergency=True, emergency_m=20), approach(90, wait_seconds=99), approach(180)]
    assert control_junction(junction(approaches=stuck, elapsed=MAX_EMERGENCY_HOLD - 1))["approach"] == 0
    assert control_junction(junction(approaches=stuck, elapsed=MAX_EMERGENCY_HOLD))["approach"] == 1


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def auth():
    return {"X-API-Token": get_or_create_api_token()}


def test_camera_check_drives_the_fallback(client, auth):
    fields = {"session": "test-fallback", "camera": "J1:1"}
    assert client.post("/api/vit/camera-check", data=fields).status_code == 401
    for _ in range(2):
        reply = client.post("/api/vit/camera-check", data=fields, headers=auth)
        assert reply.status_code == 200, reply.text
    assert reply.json()["fault"] == "offline"
    body = {"session": "test-fallback", "junctions": [junction()]}
    assert client.post("/api/vit/control", json=body, headers=auth).json()["commands"][0]["mode"] == "fixed"
    good = jpg(road_picture((480, 270)))
    for t in range(3):
        reply = client.post("/api/vit/camera-check", data={**fields, "frame_time": t}, files={"file": ("c.jpg", good, "image/jpeg")}, headers=auth)
    assert reply.json()["fault"] is None
    assert client.post("/api/vit/control", json=body, headers=auth).json()["commands"][0]["mode"] == "adaptive"


def test_camera_check_refuses_bad_input(client, auth):
    fields = {"session": "s", "camera": "J1:1"}
    assert client.post("/api/vit/camera-check", data={**fields, "camera": "../x"}, headers=auth).status_code == 422
    assert client.post("/api/vit/camera-check", data=fields, files={"file": ("c.jpg", b"not a picture", "image/jpeg")}, headers=auth).status_code == 400


def test_camera_count_uses_the_area(client, auth, monkeypatch):
    found = [{"class": "car", "confidence": 0.9, "box": [600, 300, 700, 400]}, {"class": "car", "confidence": 0.9, "box": [50, 300, 150, 400]}]
    monkeypatch.setattr(detection, "_detect_candidates", lambda frame, **kwargs: (found, None, None))
    files = {"file": ("c.jpg", jpg(road_picture()), "image/jpeg")}
    reply = client.post("/api/vit/camera-count", data={"zone": "[[0.4,0.2],[0.7,0.2],[0.7,1],[0.4,1]]"}, files=files, headers=auth)
    assert reply.status_code == 200, reply.text
    assert (reply.json()["count"], reply.json()["ignored"], reply.json()["status"]) == (1, 1, "ok")
    for zone in ("nonsense", "[[0,0],[1,1]]", "[[0,0],[1,1],[9,9]]", "[[0,0],[1,1],[NaN,1]]", "5"):
        assert client.post("/api/vit/camera-count", data={"zone": zone}, files=files, headers=auth).status_code == 422


def test_counting_area_is_saved_and_removed_without_losing_other_settings(client, auth, tmp_path, monkeypatch):
    path = tmp_path / "geometry.json"
    path.write_text(json.dumps({"default": {"median_x": 0.58}, "North": {"stop_line_y": 0.4}}), encoding="utf-8")
    monkeypatch.setenv("URBANFLOW_CAMERA_GEOMETRY", str(path))
    points = [[0.1, 0.2], [0.6, 0.2], [0.6, 0.9]]
    assert client.put("/api/camera-zones/North", json={"points": points}).status_code == 401
    reply = client.put("/api/camera-zones/North", json={"points": points}, headers=auth)
    assert reply.status_code == 200 and reply.json()["zones"]["North"] == points and reply.json()["zones"]["South"] is None
    geometry = load_camera_geometry("North")
    assert geometry.approach_zone == points and geometry.stop_line_y == 0.4 and geometry.median_x == 0.58
    assert client.put("/api/camera-zones/Up", json={"points": points}, headers=auth).status_code == 404
    assert client.put("/api/camera-zones/North", json={"points": [[0, 0], [2, 1], [1, 1]]}, headers=auth).status_code == 422
    assert client.put("/api/camera-zones/North", json={"points": None}, headers=auth).json()["zones"]["North"] is None
    assert json.loads(path.read_text(encoding="utf-8")) == {"default": {"median_x": 0.58}, "North": {"stop_line_y": 0.4}}
