"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Automated tests for multi-junction platoon coordination engine & SignalSafetyGuard.
"""
from __future__ import annotations

import os
import sys
import time
import unittest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.corridor_coordinator import (
    CoordinatorConfig,
    CorridorCoordinator,
    CorridorLink,
)


def _jstate(
    jid: str,
    now: float,
    active_approach: str = "NORTH",
    active_color: str = "GREEN",
    n_cnt: int = 8,
    e_cnt: int = 2,
    e_queue: int = 1,
    emergency: bool = False,
) -> dict:
    return {
        "junction_id": jid,
        "timestamp": now,
        "vehicle_counts_by_approach": {"NORTH": n_cnt, "SOUTH": 4, "EAST": e_cnt, "WEST": 2},
        "queue_lengths_by_approach": {"NORTH": 3, "SOUTH": 1, "EAST": e_queue, "WEST": 0},
        "active_approach": active_approach,
        "active_color": active_color,
        "current_green_duration": 15.0,
        "remaining_phase_time": 6.0,
        "emergency_active": emergency,
    }


class TestCorridorCoordinator(unittest.TestCase):
    def test_no_incoming_platoon_uses_independent_adaptive_fallback(self):
        now = time.time()
        coord = CorridorCoordinator(CoordinatorConfig(corridor_order=["INT_A", "INT_B", "INT_C"]))
        for jid in ("INT_A", "INT_B", "INT_C"):
            coord.ingest_junction_state(_jstate(jid, now), now_epoch=now)

        res = coord.evaluate_corridor(now_epoch=now, cycle_id=1)
        self.assertEqual(set(res.keys()), {"INT_A", "INT_B", "INT_C"})
        for jid, dec in res.items():
            self.assertEqual(dec["mode"], "FALLBACK_ADAPTIVE")
            self.assertIsNone(dec["proposal"])
            self.assertIn("NORTH", dec["fallback_plan"])

    def test_one_platoon_formulas_and_green_extension(self):
        now = time.time()
        cfg = CoordinatorConfig(
            corridor_order=["INT_A", "INT_B", "INT_C"],
            links={
                ("INT_A", "INT_B"): CorridorLink("INT_A", "INT_B", distance_m=120.0, default_speed_mps=12.0, retention_lambda=0.8),
                ("INT_B", "INT_C"): CorridorLink("INT_B", "INT_C", distance_m=120.0, default_speed_mps=12.0, retention_lambda=0.8),
            },
            t_startup_s=2.0,
            headway_h_s=2.0,
            speed_uncertainty_pct=0.2,
            min_green_s=8.0,
            max_green_s=45.0,
        )
        coord = CorridorCoordinator(cfg)
        coord.ingest_junction_state(_jstate("INT_B", now, active_approach="NORTH", active_color="GREEN"), now_epoch=now)

        plt = coord.generate_platoon_release(
            source_junction="INT_A",
            destination_junction="INT_B",
            approach="NORTH",
            vehicles_released=10,
            speed_mps=12.0,
            release_time=now,
            now_epoch=now,
        )
        # T_travel = 120 / 12 = 10.0s, N_arr = 0.8 * 10 = 8.0, T_need = 2.0 + 8.0 * 2.0 = 18.0s
        self.assertAlmostEqual(plt["travel_time_s"], 10.0, places=2)
        self.assertAlmostEqual(plt["estimated_arrival_time"], now + 10.0, places=2)
        self.assertAlmostEqual(plt["estimated_arrivals"], 8.0, places=2)
        self.assertAlmostEqual(plt["required_clearance_s"], 18.0, places=2)

        res = coord.evaluate_corridor(now_epoch=now + 6.0, cycle_id=1)
        dec_b = res["INT_B"]
        self.assertEqual(dec_b["mode"], "GREEN_EXTENSION")
        self.assertTrue(dec_b["approved"])
        self.assertGreaterEqual(dec_b["proposal"]["proposed_green_duration"], 8.0)
        self.assertLessEqual(dec_b["proposal"]["proposed_green_duration"], 45.0)

    def test_early_and_late_arrival_windows(self):
        now = time.time()
        coord = CorridorCoordinator(
            CoordinatorConfig(
                corridor_order=["INT_A", "INT_B", "INT_C"],
                speed_uncertainty_pct=0.20,
            )
        )
        plt = coord.generate_platoon_release(
            source_junction="INT_A",
            destination_junction="INT_B",
            approach="NORTH",
            vehicles_released=6,
            speed_mps=10.0,  # T_travel = 120/10 = 12s; fast=12m/s (10s), slow=8m/s (15s)
            release_time=now,
            now_epoch=now,
        )
        early_t, late_t = plt["arrival_window"]
        self.assertAlmostEqual(early_t, now + 10.0, places=1)
        self.assertGreater(late_t, now + 15.0)

        # Early arrival check (t = now + 10.0)
        coord.ingest_junction_state(_jstate("INT_B", now + 10.0), now_epoch=now + 10.0)
        res_early = coord.evaluate_corridor(now_epoch=now + 10.0, cycle_id=1)
        self.assertEqual(res_early["INT_B"]["mode"], "GREEN_EXTENSION")

        # Late arrival check (t = now + 15.5) in next cycle
        coord.ingest_junction_state(_jstate("INT_B", now + 15.5), now_epoch=now + 15.5)
        res_late = coord.evaluate_corridor(now_epoch=now + 15.5, cycle_id=2)
        self.assertEqual(res_late["INT_B"]["mode"], "GREEN_EXTENSION")

    def test_heavy_cross_traffic_fairness(self):
        now = time.time()
        coord = CorridorCoordinator(CoordinatorConfig(corridor_order=["INT_A", "INT_B", "INT_C"]))
        coord.ingest_junction_state(
            _jstate("INT_B", now, active_approach="NORTH", active_color="GREEN", e_cnt=24, e_queue=12),
            now_epoch=now,
        )
        coord.generate_platoon_release(
            source_junction="INT_A",
            destination_junction="INT_B",
            approach="NORTH",
            vehicles_released=6,
            speed_mps=12.0,
            release_time=now,
            now_epoch=now,
        )
        res = coord.evaluate_corridor(now_epoch=now + 4.0, cycle_id=1)
        self.assertEqual(res["INT_B"]["mode"], "FAIRNESS_HOLD_ADAPTIVE")
        self.assertIsNone(res["INT_B"]["proposal"])

    def test_stale_message_and_invalid_speed_rejected(self):
        now = time.time()
        coord = CorridorCoordinator(CoordinatorConfig(corridor_order=["INT_A", "INT_B", "INT_C"], max_message_age_s=10.0))

        with self.assertRaises(ValueError) as ctx_stale:
            coord.ingest_junction_state(_jstate("INT_B", now - 25.0), now_epoch=now)
        self.assertIn("Stale", str(ctx_stale.exception))

        with self.assertRaises(ValueError) as ctx_spd:
            coord.generate_platoon_release(
                source_junction="INT_A",
                destination_junction="INT_B",
                approach="NORTH",
                vehicles_released=5,
                speed_mps=0.0,
                release_time=now,
                now_epoch=now,
            )
        self.assertIn("Invalid speed_mps", str(ctx_spd.exception))

        with self.assertRaises(ValueError):
            coord.generate_platoon_release(
                source_junction="INT_A",
                destination_junction="INT_B",
                approach="NORTH",
                vehicles_released=5,
                speed_mps=-5.0,
                release_time=now,
                now_epoch=now,
            )

    def test_rejected_unsafe_adjustments_by_safety_guard(self):
        now = time.time()
        coord = CorridorCoordinator(CoordinatorConfig(corridor_order=["INT_A", "INT_B", "INT_C"]))
        guard = coord.safety_guard

        # 1. Conflicting green while EAST is GREEN
        ok1, msg1, _ = guard.validate_proposal(
            {
                "junction_id": "INT_B",
                "approach": "NORTH",
                "proposed_phase": "GREEN",
                "proposed_green_duration": 15.0,
                "decision_timestamp": now,
                "cycle_id": 1,
            },
            _jstate("INT_B", now, active_approach="EAST", active_color="GREEN"),
            now_epoch=now,
        )
        self.assertFalse(ok1)
        self.assertIn("Conflicting green blocked", msg1)

        # 2. Skipped clearance rejected
        ok2, msg2, _ = guard.validate_proposal(
            {
                "junction_id": "INT_B",
                "approach": "NORTH",
                "proposed_phase": "GREEN",
                "proposed_green_duration": 15.0,
                "decision_timestamp": now,
                "skip_clearance": True,
                "cycle_id": 1,
            },
            _jstate("INT_B", now, active_approach="NORTH", active_color="RED"),
            now_epoch=now,
        )
        self.assertFalse(ok2)
        self.assertIn("clearance", msg2)

        # 3. Exceeding max_green_s rejected; below min_green_s rejected
        ok3, _, _ = guard.validate_proposal(
            {
                "junction_id": "INT_B",
                "approach": "NORTH",
                "proposed_phase": "GREEN",
                "proposed_green_duration": 90.0,
                "decision_timestamp": now,
                "cycle_id": 1,
            },
            _jstate("INT_B", now, active_approach="NORTH", active_color="GREEN"),
            now_epoch=now,
        )
        self.assertFalse(ok3)

        # 4. At most 1 adjustment per junction per cycle
        ok_first, _, _ = guard.validate_proposal(
            {
                "junction_id": "INT_B",
                "approach": "NORTH",
                "proposed_phase": "GREEN",
                "proposed_green_duration": 20.0,
                "decision_timestamp": now,
                "cycle_id": 5,
            },
            _jstate("INT_B", now, active_approach="NORTH", active_color="GREEN"),
            now_epoch=now,
        )
        self.assertTrue(ok_first)
        ok_second, msg_lim, _ = guard.validate_proposal(
            {
                "junction_id": "INT_B",
                "approach": "NORTH",
                "proposed_phase": "GREEN",
                "proposed_green_duration": 22.0,
                "decision_timestamp": now,
                "cycle_id": 5,
            },
            _jstate("INT_B", now, active_approach="NORTH", active_color="GREEN"),
            now_epoch=now,
        )
        self.assertFalse(ok_second)
        self.assertIn("Adjustment limit reached", msg_lim)

    def test_three_and_four_junction_corridors_and_multiple_platoons(self):
        now = time.time()
        # 3-junction corridor
        c3 = CorridorCoordinator(CoordinatorConfig(corridor_order=["INT_A", "INT_B", "INT_C"]))
        for jid in ("INT_A", "INT_B", "INT_C"):
            c3.ingest_junction_state(_jstate(jid, now), now_epoch=now)
        c3.generate_platoon_release(
            source_junction="INT_A", destination_junction="INT_B", approach="NORTH",
            vehicles_released=8, speed_mps=12.0, release_time=now, now_epoch=now,
        )
        c3.generate_platoon_release(
            source_junction="INT_B", destination_junction="INT_C", approach="NORTH",
            vehicles_released=7, speed_mps=12.0, release_time=now, now_epoch=now,
        )
        res3 = c3.evaluate_corridor(now_epoch=now + 4.0, cycle_id=1)
        self.assertEqual(res3["INT_B"]["mode"], "GREEN_EXTENSION")
        self.assertEqual(res3["INT_C"]["mode"], "GREEN_EXTENSION")

        # 4-junction corridor
        c4 = CorridorCoordinator(CoordinatorConfig(corridor_order=["INT_A", "INT_B", "INT_C", "INT_D"]))
        for jid in ("INT_A", "INT_B", "INT_C", "INT_D"):
            c4.ingest_junction_state(_jstate(jid, now), now_epoch=now)
        c4.generate_platoon_release(
            source_junction="INT_A", destination_junction="INT_B", approach="NORTH",
            vehicles_released=9, speed_mps=12.5, release_time=now, now_epoch=now,
        )
        c4.generate_platoon_release(
            source_junction="INT_B", destination_junction="INT_C", approach="NORTH",
            vehicles_released=8, speed_mps=12.5, release_time=now, now_epoch=now,
        )
        c4.generate_platoon_release(
            source_junction="INT_C", destination_junction="INT_D", approach="NORTH",
            vehicles_released=10, speed_mps=12.5, release_time=now, now_epoch=now,
        )
        res4 = c4.evaluate_corridor(now_epoch=now + 5.0, cycle_id=1)
        self.assertEqual(res4["INT_A"]["mode"], "FALLBACK_ADAPTIVE")
        self.assertEqual(res4["INT_B"]["mode"], "GREEN_EXTENSION")
        self.assertEqual(res4["INT_C"]["mode"], "GREEN_EXTENSION")
        self.assertEqual(res4["INT_D"]["mode"], "GREEN_EXTENSION")


if __name__ == "__main__":
    unittest.main()
