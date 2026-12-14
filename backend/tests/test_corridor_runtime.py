"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Integration tests for CorridorRuntime (4 control modes, no fabricated counts, emergency dispatch).
"""
from __future__ import annotations

import os
import sys
import time
import unittest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.corridor_runtime import VALID_CONTROL_MODES, CorridorRuntime
from services.traffic_input import TrafficInputManager
from sim_bridge_contracts import SCHEMA_VERSION


class TestCorridorRuntime(unittest.TestCase):
    def test_empty_observations_never_fabricate_counts(self):
        rt = CorridorRuntime()
        res = rt.evaluate({})
        self.assertFalse(res["has_live_observations"])
        self.assertEqual(res["coordination_decisions"], {})
        self.assertEqual(res["emergency_decisions"], {})

    def test_all_four_control_modes_produce_distinct_genuine_behavior(self):
        now = time.time()
        mgr = TrafficInputManager()
        mgr.ingest_simulation_states(
            [
                {
                    "schema_version": SCHEMA_VERSION,
                    "junction_id": jid,
                    "timestamp": now,
                    "vehicle_counts_by_approach": {"NORTH": 10, "SOUTH": 4, "EAST": 2, "WEST": 2},
                    "queue_lengths_by_approach": {"NORTH": 4, "SOUTH": 1, "EAST": 1, "WEST": 0},
                    "average_speed_by_approach": {"NORTH": 8.0, "SOUTH": 9.0, "EAST": 10.0, "WEST": 10.0},
                    "current_signal_phase": "NORTH GREEN",
                    "remaining_phase_time": 10.0,
                }
                for jid in ("INT_A", "INT_B", "INT_C")
            ],
            now_epoch=now,
        )
        obs = mgr.get_all_observations(source="simulation", now_epoch=now)["junctions"]

        rt = CorridorRuntime()
        rt.coordinator.generate_platoon_release(
            source_junction="INT_A",
            destination_junction="INT_B",
            approach="NORTH",
            vehicles_released=8,
            speed_mps=12.0,
            release_time=now,
            now_epoch=now,
        )
        rt.trigger_simulated_emergency(
            source_junction="INT_A",
            destination_route=["INT_A", "INT_B", "INT_C"],
            approach="NORTH",
            eta_seconds=4.0,
        )

        # 1. Fixed
        rt.set_control_mode("fixed")
        r_fixed = rt.evaluate(obs, now_epoch=now + 3.0)
        self.assertEqual(r_fixed["coordination_decisions"]["INT_B"]["mode"], "FIXED_CYCLE")

        # 2. Independent adaptive
        rt.set_control_mode("independent_adaptive")
        r_indep = rt.evaluate(obs, now_epoch=now + 3.0)
        self.assertEqual(r_indep["coordination_decisions"]["INT_B"]["mode"], "INDEPENDENT_ADAPTIVE")
        self.assertIn("fallback_plan", r_indep["coordination_decisions"]["INT_B"])

        # 3. Coordinated (platoon green extension, no emergency preemption)
        rt.set_control_mode("coordinated")
        r_coord = rt.evaluate(obs, now_epoch=now + 3.0)
        self.assertEqual(r_coord["coordination_decisions"]["INT_B"]["mode"], "GREEN_EXTENSION")
        self.assertEqual(r_coord["emergency_decisions"], {})

        # 4. Coordinated + Emergency Priority
        rt.set_control_mode("coordinated_emergency")
        r_emg = rt.evaluate(obs, now_epoch=now + 3.0)
        self.assertTrue(r_emg["emergency_decisions"]["INT_B"]["emergency_active"])
        self.assertEqual(set(VALID_CONTROL_MODES), {"fixed", "independent_adaptive", "coordinated", "coordinated_emergency"})


if __name__ == "__main__":
    unittest.main()
