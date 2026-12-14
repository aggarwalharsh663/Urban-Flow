# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Automated verification suite for TRAFFIC COMMAND: Urban Flow."""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from simulation.simulator import TrafficSimulator
from signals.traffic_light import IntersectionSignals
from sumo.sumo_connector import SumoConnector


def test_signal_conflict_prevention():
    sig = IntersectionSignals("INT_B")
    sig.set_ns_green()
    ok, msg = sig.try_set_movement("EAST_THRU", "GREEN")
    assert not ok, "Conflicting EAST_THRU should be blocked while NORTH_THRU is GREEN"
    assert "Conflict blocked" in msg

    sig.set_all_red()
    ok2, _ = sig.try_set_movement("EAST_THRU", "GREEN")
    assert ok2, "EAST_THRU should be allowed when all signals are RED"


def test_ambulance_and_two_ambulance_scenarios():
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.load_scenario("ambulance_red")
        for _ in range(180):  # 6 seconds
            sim.step(1.0 / 30.0)
        state = sim.get_state()
        assert any(v["emg"] for v in state["vehicles"]), "Ambulance should be active"
        assert any("detected" in e["msg"].lower() or "emergency" in e["msg"].lower() for e in state["event_log"])

        sim.load_scenario("two_ambulances")
        for _ in range(120):
            sim.step(1.0 / 30.0)
        sig_b = sim.get_state()["signals"]["INT_B"]["states"]
        # Ensure never both NORTH_THRU and EAST_THRU green simultaneously
        assert not (sig_b["NORTH_THRU"] == "GREEN" and sig_b["EAST_THRU"] == "GREEN"), "Conflicting greens detected!"


def test_modes_comparison_and_export():
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.load_scenario("heavy_cross")
        for mode in ("fixed", "coordinated"):
            sim.signal_mode = mode
            for _ in range(90):
                sim.step(1.0 / 30.0)
        res = sim.metrics.export_results(sim.scenario, sim.signal_mode, sim.last_summary)
        assert os.path.isfile(res["csv_path"])
        assert os.path.isfile(res["json_path"])
        with open(res["json_path"], "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data["scenario"] == "heavy_cross"
        comp = sim.get_state()["comparison"]
        assert set(comp.keys()) == {"fixed", "coordinated"}


def test_sumo_config_generation():
    with tempfile.TemporaryDirectory() as tmp:
        conn = SumoConnector(tmp)
        cfg = conn.generate_corridor_config()
        assert os.path.isfile(cfg)
        assert os.path.isfile(os.path.join(tmp, "corridor.rou.xml"))


def _assert_no_signal_conflicts(state: dict):
    from signals.traffic_light import CONFLICTS
    for iid, sig in state["signals"].items():
        states = sig["states"]
        for mov, color in states.items():
            if color in ("GREEN", "YELLOW"):
                for conf in CONFLICTS.get(mov, set()):
                    assert states.get(conf) not in ("GREEN", "YELLOW"), (
                        f"Conflict at {iid}: {mov}={color} and {conf}={states.get(conf)}"
                    )


def test_three_and_four_connected_junctions():
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        # 3 connected junctions
        res3 = sim.configure_corridor(num_junctions=3, spacing=120.0)
        assert res3["ok"]
        c3 = res3["corridor"]
        assert c3["num_junctions"] == 3
        assert c3["corridor_order"] == ["INT_A", "INT_B", "INT_C"]
        assert len(c3["road_segments"]) == 4  # A->B, B->A, B->C, C->B
        assert set(sim.get_state()["signals"].keys()) == {"INT_A", "INT_B", "INT_C"}

        # 4 connected junctions
        res4 = sim.configure_corridor(num_junctions=4, spacing=120.0)
        assert res4["ok"]
        c4 = res4["corridor"]
        assert c4["num_junctions"] == 4
        assert c4["corridor_order"] == ["INT_A", "INT_B", "INT_C", "INT_D"]
        assert len(c4["road_segments"]) == 6  # A<->B, B<->C, C<->D
        assert set(sim.get_state()["signals"].keys()) == {"INT_A", "INT_B", "INT_C", "INT_D"}


def test_independent_signal_states_and_no_conflicts():
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.configure_corridor(num_junctions=4, spacing=120.0)
        sim.signal_mode = "fixed"
        for _ in range(30):
            sim.step(1.0 / 30.0)
        state = sim.get_state()
        phases = {iid: sig["phase"] for iid, sig in state["signals"].items()}
        # Independent per-junction controllers should maintain distinct phases
        assert len(set(phases.values())) > 1, f"Expected independent phases, got {phases}"
        _assert_no_signal_conflicts(state)

        # Coordinated mode also has no conflicting greens
        sim.signal_mode = "coordinated"
        for _ in range(90):
            sim.step(1.0 / 30.0)
        _assert_no_signal_conflicts(sim.get_state())


def test_vehicles_travel_through_all_junctions_and_turn():
    from traffic.vehicle import TurnIntent
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.configure_corridor(num_junctions=3, spacing=120.0)
        sim.vehicle_mgr.reset()
        sim.vehicle_mgr.generator.enabled = False
        # Force all signals green for NORTH so a straight vehicle & turning vehicle traverse smoothly
        for sig in sim.intersections.values():
            sig.manual_override = True
            sig.set_approach_green("NORTH")

        v_thru = sim.vehicle_mgr.spawn_vehicle("NORTH", "Sedan", TurnIntent.STRAIGHT, sim.sim_time, "INT_B", force=True)
        v_turn = sim.vehicle_mgr.spawn_vehicle("NORTH", "Hatchback", TurnIntent.LEFT, sim.sim_time, "INT_C", force=True)
        assert v_thru is not None and v_turn is not None
        # Offset turning vehicle behind straight vehicle so they don't overlap at spawn
        v_turn.z -= 12.0

        for _ in range(1800):  # up to 60s
            sim.step(1.0 / 30.0)
            if v_thru.completed and v_turn.completed:
                break

        assert v_thru.completed, "Straight vehicle should complete full 3-junction corridor"
        assert {"INT_A", "INT_B", "INT_C"}.issubset(v_thru.passed_intersections), (
            f"Expected INT_A, INT_B, INT_C in passed_intersections, got {v_thru.passed_intersections}"
        )
        assert v_turn.completed, "Turning vehicle should travel through INT_A, INT_B and turn at INT_C"
        assert {"INT_A", "INT_B", "INT_C"}.issubset(v_turn.passed_intersections), (
            f"Turning vehicle should pass INT_A..INT_C, got {v_turn.passed_intersections}"
        )
        assert v_turn.x > 50.0, f"North->Left (Indian left-side) should exit East (+X), got x={v_turn.x}"


def test_downstream_queues_and_collision_avoidance():
    from traffic.vehicle import TurnIntent
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.configure_corridor(num_junctions=3, spacing=120.0)
        sim.vehicle_mgr.reset()
        sim.vehicle_mgr.generator.enabled = False
        # INT_A is green for NORTH, INT_B is RED for NORTH -> queue builds at downstream INT_B
        sim.intersections["INT_A"].manual_override = True
        sim.intersections["INT_A"].set_approach_green("NORTH")
        sim.intersections["INT_B"].manual_override = True
        sim.intersections["INT_B"].set_approach_green("EAST")  # NORTH is RED at INT_B

        vehicles = []
        for i in range(4):
            v = sim.vehicle_mgr.spawn_vehicle("NORTH", "Sedan", TurnIntent.STRAIGHT, sim.sim_time, "INT_B", force=True)
            v.z = -30.0 - i * 10.0  # placed between INT_A and INT_B approaching INT_B
            v.waypoint_idx = 1
            vehicles.append(v)

        for _ in range(300):  # 10s
            sim.step(1.0 / 30.0)

        state = sim.get_state()
        q_b_north = state["metrics"]["queues_by_int"]["INT_B"]["NORTH"]
        assert q_b_north >= 2, f"Expected downstream queue at INT_B NORTH, got {q_b_north}"

        # Collision avoidance: no two active vehicles in the same lane overlap
        by_lane = {}
        for v in sim.vehicle_mgr.vehicles:
            if not v.completed:
                by_lane.setdefault(v.lane, []).append(v)
        for lane_vehs in by_lane.values():
            lane_vehs.sort(key=lambda x: x.z)
            for i in range(len(lane_vehs) - 1):
                gap = abs(lane_vehs[i + 1].z - lane_vehs[i].z) - 0.5 * (lane_vehs[i + 1].length + lane_vehs[i].length)
                assert gap >= -0.05, f"Collision/overlap detected in lane {lane_vehs[i].lane}: gap={gap:.2f}m"


def test_emergency_movement_and_corridor_scenarios_and_reset():
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.configure_corridor(num_junctions=4, spacing=120.0)

        # Low, medium, heavy scenarios + per-junction volume differences
        for sc_id in ("corridor_low", "corridor_medium", "corridor_heavy"):
            res = sim.load_scenario(sc_id)
            assert res["ok"]
            for _ in range(60):
                sim.step(1.0 / 30.0)
            st = sim.get_state()
            _assert_no_signal_conflicts(st)
            j_rates = st["generator"]["junction_rates"]
            assert j_rates["INT_B"]["EAST"]["CAR"] != j_rates["INT_D"]["EAST"]["CAR"]

        # Emergency vehicle movement across corridor
        sim.load_scenario("ambulance_red")
        for _ in range(150):
            sim.step(1.0 / 30.0)
        assert any(v["emg"] for v in sim.get_state()["vehicles"])

        # Junction reset and simulation restart
        sim.configure_corridor(num_junctions=3, spacing=100.0)
        assert sim.sim_time == 0.0
        assert len(sim.intersections) == 3
        sim.load_scenario("normal_city")
        assert sim.sim_time == 0.0
        assert len(sim.get_state()["signals"]) == 3


def test_map_bridge_corridor_load_safe_guard_and_selection():
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.configure_corridor(num_junctions=4, spacing=120.0)
        # Advance simulation so it is actively running (sim_time > 0, paused=False)
        for _ in range(10):
            sim.step(1.0 / 30.0)
        assert sim.sim_time > 0.0 and not sim.paused

        # Safe guard prevents corrupting a running simulation
        blocked = sim.configure_corridor(
            num_junctions=3,
            spacing=150.0,
            custom_positions={"INT_A": (0.0, -150.0), "INT_B": (0.0, 0.0), "INT_C": (0.0, 180.0)},
            safe_guard=True,
        )
        assert not blocked["ok"] and blocked["conflict"]
        assert len(sim.intersections) == 4  # Unchanged!

        # Pause simulation and apply mapped 3-junction corridor from 2D map
        sim.paused = True
        res = sim.configure_corridor(
            num_junctions=3,
            spacing=165.0,
            custom_positions={"INT_A": (0.0, -150.0), "INT_B": (0.0, 0.0), "INT_C": (0.0, 180.0)},
            metadata={"junction_mapping": {"map_to_sim": {"JCT-01": "INT_A", "JCT-02": "INT_B", "JCT-03": "INT_C"}}},
            safe_guard=True,
        )
        assert res["ok"]
        assert res["corridor"]["corridor_order"] == ["INT_A", "INT_B", "INT_C"]
        assert res["corridor"]["intersections"]["INT_A"]["z"] == -150.0
        assert res["corridor"]["intersections"]["INT_C"]["z"] == 180.0

        # Selecting mapped junction updates simulator state
        sel = sim.select_junction("INT_C")
        assert sel["ok"] and sel["selected_junction"] == "INT_C"
        assert sim.get_state()["selected_junction"] == "INT_C"


def test_bridge_contracts_and_signal_safety_in_simulator():
    import time
    from simulation.bridge_contracts import SCHEMA_VERSION, new_message_id

    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.configure_corridor(num_junctions=3, spacing=120.0)

        # Valid junction states
        j_states = sim.get_junction_states_v1()
        assert len(j_states) == 3
        assert j_states[0]["schema_version"] == SCHEMA_VERSION

        # Invalid signal transition: INT_B currently has EAST GREEN; direct NORTH GREEN without clearance must be rejected
        sim.intersections["INT_B"].set_approach_green("EAST")
        code, res = sim.apply_safe_signal_decision({
            "schema_version": SCHEMA_VERSION,
            "message_id": new_message_id("sig"),
            "junction_id": "INT_B",
            "approach": "NORTH",
            "proposed_phase": "GREEN",
            "proposed_green_duration": 10.0,
            "decision_reason": "Conflicting green attempt",
            "decision_timestamp": time.time(),
        })
        assert code == 422 and not res["ok"], f"Expected 422 conflict rejection, got {code} {res}"

        # Safe transition: ALL_RED clearance -> NORTH GREEN succeeds
        code_red, _ = sim.apply_safe_signal_decision({
            "schema_version": SCHEMA_VERSION,
            "message_id": new_message_id("sig"),
            "junction_id": "INT_B",
            "approach": "NORTH",
            "proposed_phase": "ALL_RED",
            "proposed_green_duration": 1.0,
            "decision_reason": "Clearance",
            "decision_timestamp": time.time(),
        })
        assert code_red == 200

        mid_ok = new_message_id("sig")
        code_ok, _ = sim.apply_safe_signal_decision({
            "schema_version": SCHEMA_VERSION,
            "message_id": mid_ok,
            "junction_id": "INT_B",
            "approach": "NORTH",
            "proposed_phase": "GREEN",
            "proposed_green_duration": 12.0,
            "decision_reason": "Safe transition",
            "decision_timestamp": time.time(),
        })
        assert code_ok == 200

        # Duplicate message_id rejected (409)
        code_dup, _ = sim.apply_safe_signal_decision({
            "schema_version": SCHEMA_VERSION,
            "message_id": mid_ok,
            "junction_id": "INT_B",
            "approach": "NORTH",
            "proposed_phase": "YELLOW",
            "proposed_green_duration": 3.0,
            "decision_reason": "Duplicate test",
            "decision_timestamp": time.time(),
        })
        assert code_dup == 409

        # Lifecycle control (pause/resume/stop)
        c_p, r_p = sim.control_lifecycle("pause")
        assert c_p == 200 and r_p["paused"] is True
        c_r, r_r = sim.control_lifecycle("resume")
        assert c_r == 200 and r_r["paused"] is False


if __name__ == "__main__":
    test_signal_conflict_prevention()
    test_ambulance_and_two_ambulance_scenarios()
    test_modes_comparison_and_export()
    test_sumo_config_generation()
    test_three_and_four_connected_junctions()
    test_independent_signal_states_and_no_conflicts()
    test_vehicles_travel_through_all_junctions_and_turn()
    test_downstream_queues_and_collision_avoidance()
    test_emergency_movement_and_corridor_scenarios_and_reset()
    test_map_bridge_corridor_load_safe_guard_and_selection()
    test_bridge_contracts_and_signal_safety_in_simulator()
    print("ALL TESTS PASSED!")
