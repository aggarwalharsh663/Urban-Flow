# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import pytest
from fastapi.testclient import TestClient

import main
from security_config import get_or_create_api_token
from services.vit_controller import MAX_RED, MIN_GREEN, assign_directions, control_junction, control_network


def approach(from_deg, vehicles=0, stopped=0, wait=0, emergency=False):
    return {"from_deg": from_deg, "vehicles": vehicles, "stopped": stopped, "wait_seconds": wait, "emergency": emergency}


def junction(approaches, current=0, elapsed=10):
    return {"id": "J2", "name": "H Block jn", "current": current, "elapsed": elapsed, "approaches": approaches}


def test_directions_are_distinct_and_match_bearing():
    assert assign_directions([2, 92, 181, 268]) == ["North", "East", "South", "West"]
    assert len(set(assign_directions([40, 50, 60]))) == 3
    assert len(assign_directions([0, 60, 120, 180, 240])) == 5


def test_empty_green_moves_to_busiest_approach():
    result = control_junction(junction([approach(0), approach(90, 3, 3, 5), approach(180, 12, 10, 20)]))
    assert result["approach"] == 2 and result["direction"] == "South"


def test_holds_green_while_time_remains_then_switches():
    roads = [approach(0, 10, 0, 0), approach(90, 4, 4, 10)]
    assert control_junction(junction(roads, elapsed=6))["approach"] == 0
    assert control_junction(junction(roads, elapsed=200))["approach"] == 1


def test_minimum_green_and_longest_wait():
    roads = [approach(0), approach(90, 20, 20, 10), approach(180, 1, 1, 75)]
    assert control_junction(junction(roads, elapsed=2))["approach"] == 0
    assert control_junction(junction(roads, elapsed=6))["approach"] == 2


def test_ambulance_goes_first():
    roads = [approach(0, 20, 0, 0), approach(90, 1, 1, 1, emergency=True)]
    result = control_junction(junction(roads, elapsed=1))
    assert result["approach"] == 1 and result["emergency"]


def test_busier_approach_gets_more_green():
    result = control_junction(junction([approach(0, 20, 5, 5), approach(180, 3, 3, 5)]))
    assert result["green_times"][0] > result["green_times"][1]


@pytest.fixture
def client():
    return TestClient(main.app)


def test_endpoint_needs_auth_and_validates(client):
    body = {"junctions": [junction([approach(0, 2), approach(180, 5, 5, 9)])]}
    assert client.post("/api/vit/control", json=body).status_code == 401
    headers = {"X-API-Token": get_or_create_api_token()}
    ok = client.post("/api/vit/control", json=body, headers=headers)
    assert ok.status_code == 200 and ok.json()["commands"][0]["id"] == "J2"
    body["junctions"][0]["current"] = 5
    assert client.post("/api/vit/control", json=body, headers=headers).status_code == 422


def test_only_the_simulation_can_be_framed(client):
    sim = client.get("/vit-sim/index.html")
    assert sim.status_code == 200
    assert sim.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "'unsafe-inline'" not in sim.headers["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    assert client.get("/api/health").headers["X-Frame-Options"] == "DENY"
    assert client.get("/vit-sim/../backend/main.py").status_code == 404


def test_missing_corridor_addon_answers_503(client):
    headers = {"X-API-Token": get_or_create_api_token()}
    if not isinstance(main.SIM_BRIDGE_CLIENT, getattr(main, "_AddOnMissing", ())):
        pytest.skip("corridor add-on installed")
    assert client.get("/api/v1/bridge/health", headers=headers).status_code == 503


def test_multi_video_report_is_saved_without_corridor_addon(client, tmp_path):
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    clip = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 5, (320, 240))
    for i in range(10):
        writer.write(np.full((240, 320, 3), 60 + i, dtype=np.uint8))
    writer.release()
    response = client.post(
        "/api/analyse-multi-video",
        headers={"X-API-Token": get_or_create_api_token()},
        files={"north_file": ("n.mp4", clip.read_bytes(), "video/mp4")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["source"] == "multi_video"


def test_the_desktop_app_decides_like_the_web_version():
    import ipc_worker

    traffic = [junction([approach(0, 2), approach(180, 5, 5, 9)])]
    assert ipc_worker.handle_vit_control({"junctions": traffic}) == {"commands": control_network(traffic), "cameras": []}
    for wrong in ({}, {"junctions": []}, {"junctions": [{**traffic[0], "current": 5}]}, {"junctions": "x"}):
        with pytest.raises(ValueError, match="^Invalid request"):
            ipc_worker.handle_vit_control(wrong)


def test_the_desktop_app_has_the_same_rules_for_the_simulation():
    text = (main.VIT_SIM_DIR.parent / "frontend/electron/main.cjs").read_text(encoding="utf-8")
    for rule in main._build_vit_sim_csp().split("; "):
        if not rule.startswith(("script-src", "frame-ancestors")):
            assert all(part in text for part in rule.split()), rule


def test_the_campus_is_not_held_up_by_a_video():
    """Everything else waits in one queue behind the running analysis."""
    source = (main.VIT_SIM_DIR.parent / "backend/ipc_worker.py").read_text(encoding="utf-8")
    assert '"vit-control"' in source.split("FAST_ACTIONS = {")[1].split("}")[0]


def test_a_road_that_looks_empty_still_gets_a_turn():
    # the camera may have missed a bike there, and nobody may wait at red for ever
    def choose(green, red_seconds, elapsed):
        roads = [green, {**approach(90), "red_seconds": red_seconds}, approach(180, 9, 9, 40)]
        return control_junction(junction(roads, elapsed=elapsed))["approach"]

    assert choose(approach(0), MAX_RED, MIN_GREEN) == 1
    assert choose(approach(0), MAX_RED, MIN_GREEN - 1) == 0
    assert choose(approach(0), MAX_RED - 1, MIN_GREEN) == 2
    assert choose(approach(0, 6), MAX_RED, MIN_GREEN) == 0  # a green that still serves traffic is not cut short
    assert choose(approach(0, 6), MAX_RED, 200) == 1
    alone = [approach(0), {**approach(90), "red_seconds": MAX_RED}]
    assert control_junction(junction(alone, elapsed=300))["approach"] == 1
