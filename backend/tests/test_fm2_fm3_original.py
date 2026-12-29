# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
"""What the original audit names for FM-3 beyond the first fix: reading without changing, the priority limit, whole snapshots."""
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

pytest.importorskip("sim_bridge_client")
import main  # noqa: E402
from security_config import get_or_create_api_token  # noqa: E402
from services.corridor_runtime import CorridorRuntime  # noqa: E402
from services.emergency_corridor import EmergencyCorridorConfig, EmergencyCorridorCoordinator  # noqa: E402
from services.traffic_input import TrafficInputManager  # noqa: E402

JUNCTIONS = ("INT_A", "INT_B", "INT_C", "INT_D")
SIDES = ("NORTH", "SOUTH", "EAST", "WEST")


# --- FM-3: priority -------------------------------------------------------------------------------------------------------------
def emergency(eid="E1", approach="NORTH", now=1000.0):
    return {"emergency_id": eid, "source": "simulation", "source_junction": "INT_A", "destination_route": ["INT_A"], "approach": approach,
            "confidence": 0.9, "confirmation_status": "CONFIRMED", "estimated_arrival_time": now}


def coordinator(**settings):
    return EmergencyCorridorCoordinator(EmergencyCorridorConfig(emergency_timeout_s=10_000, **settings))


def test_the_limit_of_the_priority_is_followed_by_a_real_pause():
    c = coordinator()
    c.receive_emergency_event(emergency(), now_epoch=1000)
    modes = {t: c.evaluate_priority({}, now_epoch=1000 + t)["INT_A"]["mode"] for t in range(0, 120, 2)}
    held = [t for t, mode in modes.items() if mode == "EMERGENCY_PRIORITY"]
    assert held[0] == 0 and 34 in held and not [t for t in held if 36 <= t < 56]
    assert [t for t in held if t >= 56], "the priority must come back after the pause"


def test_another_emergency_does_not_end_the_pause():
    c = coordinator()
    c.receive_emergency_event(emergency(), now_epoch=1000)
    for t in range(0, 38, 2):
        c.evaluate_priority({}, now_epoch=1000 + t)
    c.receive_emergency_event(emergency("E2", now=1040), now_epoch=1040)
    assert c.evaluate_priority({}, now_epoch=1040)["INT_A"]["mode"] == "NORMAL_ADAPTIVE"


def test_other_junctions_are_not_held_up_by_the_pause():
    c = coordinator()
    c.receive_emergency_event(emergency(), now_epoch=1000)
    for t in range(0, 38, 2):
        c.evaluate_priority({}, now_epoch=1000 + t)
    c.receive_emergency_event({**emergency("E2", now=1040), "destination_route": ["INT_B"]}, now_epoch=1040)
    assert c.evaluate_priority({}, now_epoch=1040)["INT_B"]["mode"] == "EMERGENCY_PRIORITY"


def test_the_history_gets_an_entry_only_when_the_priority_changes():
    c = coordinator(max_preemption_s=10_000)
    count = lambda: sum(e["action"] == "PRIORITY_ASSIGNED" for e in c.decision_log)  # noqa: E731
    c.receive_emergency_event(emergency(), now_epoch=1000)
    for t in range(600):
        c.evaluate_priority({}, now_epoch=1000 + t)
    assert count() == 1 and c.decision_log[0]["action"] == "EMERGENCY_CONFIRMED", "older entries were pushed out"
    c.receive_emergency_event(emergency("E2", "EAST", now=900), now_epoch=1600)
    c.evaluate_priority({}, now_epoch=1601)
    c.evaluate_priority({}, now_epoch=1602)
    assert count() == 2


# --- FM-3: all junctions or none ---------------------------------------------------------------------------------------------------
def snapshot(now, **changes):
    return [{"schema_version": "1.0.0", "message_id": f"m{j}{now}", "junction_id": j, "timestamp": now, "source": "simulation",
             "vehicle_counts_by_approach": dict.fromkeys(SIDES, 4), "queue_lengths_by_approach": dict.fromkeys(SIDES, 1),
             "average_speed_by_approach": dict.fromkeys(SIDES, 5.0), "current_signal_phase": "NORTH GREEN", "remaining_phase_time": 5.0,
             **changes.get(j, {})} for j in JUNCTIONS]


def test_one_invalid_junction_refuses_the_whole_snapshot():
    m, now = TrafficInputManager(), time.time()
    with pytest.raises(ValueError):
        m.ingest_simulation_states(snapshot(now, INT_D={"vehicle_counts_by_approach": {}}), now_epoch=now)
    assert m._stores["simulation"] == {}
    assert len(m.ingest_simulation_states(snapshot(now), now_epoch=now)) == 4, "the refused one must not count as seen"
    later = snapshot(now + 1)
    with pytest.raises(ValueError, match="Duplicate"):
        m.ingest_simulation_states([later[0], snapshot(now)[1]], now_epoch=now + 1)
    assert m._stores["simulation"]["INT_A"]["timestamp"] == round(now, 3)


# --- FM-3: GET changes nothing ----------------------------------------------------------------------------------------------------
class Simulator:
    connected, asked = True, 0

    def get_junction_states(self, valid):
        self.asked += 1
        return (200, {"junctions": snapshot(time.time())}) if self.connected else (503, {"msg": "off"})

    def call(self, operation, payload=None):
        if not self.connected:
            return 503, {"ok": False, "msg": "off"}
        return 200, {"signals": {"INT_A": {"phase": "EAST GREEN", "remaining": 3}}} if operation == "state" else {"ok": True}

    def get_health_status(self):
        return {"status": "CONNECTED"}


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(main, "SIM_BRIDGE_CLIENT", Simulator())
    monkeypatch.setattr(main, "GLOBAL_TRAFFIC_INPUT", TrafficInputManager())
    monkeypatch.setattr(main, "GLOBAL_CORRIDOR_RUNTIME", CorridorRuntime())
    monkeypatch.setattr(main, "_corridor_signals", None)
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)
    return TestClient(main.app, base_url="http://127.0.0.1:8000", headers={"Authorization": f"Bearer {get_or_create_api_token()}"})


def everything():
    t, r = main.GLOBAL_TRAFFIC_INPUT, main.GLOBAL_CORRIDOR_RUNTIME
    e = r.emergency_coord
    return repr([t._stores, list(t._dedup._order), t._active_source, r.control_mode, r.scenario, r._last_decisions, r._last_emergency_decisions,
                 e._active, e._preemption_started_at, e._cooldown_until, e.decision_log, vars(r.coordinator)])


def test_get_requests_change_nothing(app):
    assert app.post("/api/v1/traffic-input/source", json={"source": "simulation"}).status_code == 200
    app.post("/api/v1/corridor/emergency/simulate", json={"source_junction": "INT_A", "approach": "NORTH", "eta_seconds": 1})
    main._update_corridor()
    before = everything()
    for _ in range(3):
        for path in ("/api/v1/corridor/dashboard-state", "/api/v1/traffic-input/observations", "/api/v1/traffic-input/observations?source=simulation",
                     "/api/v1/traffic-input/observations?source=simulation&junction_id=INT_A", "/api/v1/traffic-input/status"):
            assert app.get(path).status_code == 200
    assert everything() == before


def test_the_page_still_sees_live_traffic_and_decisions(app):
    live = app.get("/api/v1/traffic-input/observations?source=simulation").json()
    assert set(live["junctions"]) == set(JUNCTIONS) and live["junctions"]["INT_A"]["is_fresh"]
    assert app.get("/api/v1/traffic-input/observations?source=simulation&junction_id=INT_B").json()["observation"]["junction_id"] == "INT_B"
    assert app.get("/api/v1/traffic-input/observations?source=simulation&junction_id=INT_X").status_code == 400
    app.post("/api/v1/traffic-input/source", json={"source": "simulation"})
    app.post("/api/v1/corridor/emergency/simulate", json={"source_junction": "INT_A", "approach": "NORTH", "eta_seconds": 1})
    main._update_corridor()
    state = app.get("/api/v1/corridor/dashboard-state").json()
    assert state["has_live_observations"] and set(state["traffic_input"]["observations"]) == set(JUNCTIONS)
    assert set(state["coordination_decisions"]) >= set(JUNCTIONS)
    first = state["emergency_decisions"]["INT_A"]
    assert first["mode"] == "EMERGENCY_PRIORITY" and first["requires_clearance_before_green"], "the simulator's lights must count"


def test_a_change_is_visible_at_once(app):
    main.GLOBAL_TRAFFIC_INPUT.set_active_source("simulation")
    main._update_corridor()
    app.post("/api/v1/corridor/control-mode", json={"mode": "fixed"})
    state = app.get("/api/v1/corridor/dashboard-state").json()
    assert state["control_mode"] == "fixed" and state["coordination_decisions"]["INT_A"]["mode"] == "FIXED_CYCLE"
    app.post("/api/v1/traffic-input/source", json={"source": "camera"})
    state = app.get("/api/v1/corridor/dashboard-state").json()
    assert not state["has_live_observations"] and state["coordination_decisions"] == {}, "decisions of the other source"


def test_a_camera_observation_is_decided_at_once(app):
    sides = {s: {"vehicle_count": 3} for s in SIDES}
    assert app.post("/api/v1/traffic-input/camera", json={"junction_id": "INT_A", "approaches": sides}).status_code == 200
    assert "INT_A" in app.get("/api/v1/corridor/dashboard-state").json()["coordination_decisions"]


def test_a_scenario_that_did_not_start_is_not_shown(app):
    main.SIM_BRIDGE_CLIENT.connected = False
    answer = app.post("/api/v1/corridor/scenario", json={"scenario": "heavy_cross"}).json()
    assert answer["simulator_synced"] is False and answer["scenario"] == "normal_city"
    assert app.get("/api/v1/corridor/dashboard-state").json()["scenario"] == "normal_city"
    main.SIM_BRIDGE_CLIENT.connected = True
    assert app.post("/api/v1/corridor/scenario", json={"scenario": "heavy_cross"}).json()["scenario"] == "heavy_cross"
    assert app.get("/api/v1/corridor/dashboard-state").json()["scenario"] == "heavy_cross"


def test_the_server_moves_the_corridor_by_itself(app, monkeypatch):
    monkeypatch.setattr(main, "CORRIDOR_SECONDS", 0.05)
    monkeypatch.setattr(main, "warmup_model", lambda **k: None)
    main.GLOBAL_TRAFFIC_INPUT.set_active_source("simulation")
    with TestClient(main.app, base_url="http://127.0.0.1:8000"):
        end = time.time() + 5
        while main.SIM_BRIDGE_CLIENT.asked < 3 and time.time() < end:
            time.sleep(0.02)
    asked = main.SIM_BRIDGE_CLIENT.asked
    assert asked >= 3 and main.GLOBAL_CORRIDOR_RUNTIME.snapshot()["has_live_observations"]
    time.sleep(0.2)
    assert main.SIM_BRIDGE_CLIENT.asked == asked, "it must end with the server"


def test_without_new_traffic_the_simulator_is_left_alone(app, monkeypatch):
    monkeypatch.setattr(Simulator, "call", lambda *a: pytest.fail("asked for nothing"))
    monkeypatch.setattr(Simulator, "get_junction_states", lambda *a: pytest.fail("asked for nothing"))
    main._update_corridor()
