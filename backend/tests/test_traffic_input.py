"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Automated tests for normalized traffic observation input layer (Mode A Camera & Mode B Simulation).
"""
from __future__ import annotations

import os
import sys
import time
import unittest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Import directly from services.traffic_input? security_config is imported by traffic_input.
# Check if security_config is importable; if not (e.g. missing optional deps), test pure module import.
from services.traffic_input import TrafficInputManager
from sim_bridge_contracts import SCHEMA_VERSION


def _sample_camera_result() -> dict:
    return {
        "counts": {"North": 14, "South": 9, "East": 22, "West": 11},
        "total_count": 56,
        "directional_metrics": {
            "North": {"unique_vehicles": 14, "stationary_vehicles": 6, "average_speed_mps": 4.2},
            "South": {"unique_vehicles": 9, "stationary_vehicles": 3, "average_speed_mps": 6.5},
            "East": {"unique_vehicles": 22, "stationary_vehicles": 11, "average_speed_mps": 2.8},
            "West": {"unique_vehicles": 11, "stationary_vehicles": 4, "average_speed_mps": 5.9},
        },
        "analysis_provider": "local-yolo-multi-video-tracker",
    }


def _sample_sim_state(jid: str, ts: float, n_count: int = 5) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "junction_id": jid,
        "timestamp": ts,
        "vehicle_counts_by_approach": {"NORTH": n_count, "SOUTH": 4, "EAST": 3, "WEST": 2},
        "queue_lengths_by_approach": {"NORTH": 2, "SOUTH": 1, "EAST": 1, "WEST": 0},
        "average_speed_by_approach": {"NORTH": 7.5, "SOUTH": 8.0, "EAST": 9.1, "WEST": 10.2},
        "current_signal_phase": "NORTH GREEN",
        "remaining_phase_time": 8.0,
    }


class TestTrafficInputManager(unittest.TestCase):
    def test_camera_observations_and_stop_line_metrics_preserved(self):
        mgr = TrafficInputManager()
        now = time.time()
        bundle = mgr.ingest_camera_analysis(
            junction_id="INT_B",
            analysis_result=_sample_camera_result(),
            timestamp=now,
            now_epoch=now,
        )
        self.assertEqual(bundle["junction_id"], "INT_B")
        self.assertEqual(bundle["source"], "camera")
        self.assertTrue(bundle["is_fresh"])
        self.assertEqual(bundle["approaches"]["NORTH"]["vehicle_count"], 14)
        self.assertEqual(bundle["approaches"]["NORTH"]["queue_length"], 6)
        self.assertEqual(bundle["approaches"]["EAST"]["vehicle_count"], 22)

    def test_simulation_observations_and_multiple_junctions(self):
        mgr = TrafficInputManager()
        now = time.time()
        states = [
            _sample_sim_state("INT_A", now, n_count=3),
            _sample_sim_state("INT_B", now, n_count=8),
            _sample_sim_state("INT_C", now, n_count=12),
        ]
        ingested = mgr.ingest_simulation_states(states, now_epoch=now)
        self.assertEqual(len(ingested), 3)
        mgr.set_active_source("simulation")
        all_obs = mgr.get_all_observations(now_epoch=now)
        self.assertEqual(set(all_obs["junctions"].keys()), {"INT_A", "INT_B", "INT_C"})
        self.assertEqual(all_obs["junctions"]["INT_C"]["approaches"]["NORTH"]["vehicle_count"], 12)
        self.assertEqual(all_obs["junctions"]["INT_C"]["source"], "simulation")

    def test_stale_observations_rejected(self):
        mgr = TrafficInputManager(max_age_seconds=10.0)
        now = time.time()
        with self.assertRaises(ValueError) as ctx:
            mgr.ingest_camera_analysis(
                junction_id="INT_B",
                analysis_result=_sample_camera_result(),
                timestamp=now - 25.0,
                now_epoch=now,
            )
        self.assertIn("Stale", str(ctx.exception))

    def test_missing_approaches_rejected(self):
        mgr = TrafficInputManager()
        now = time.time()
        bad_res = _sample_camera_result()
        del bad_res["counts"]["West"]
        with self.assertRaises(ValueError) as ctx:
            mgr.ingest_camera_analysis(
                junction_id="INT_B",
                analysis_result=bad_res,
                timestamp=now,
                now_epoch=now,
            )
        self.assertIn("Missing approaches", str(ctx.exception))
        self.assertIn("WEST", str(ctx.exception))

    def test_incorrect_and_mismatched_junction_ids_rejected(self):
        mgr = TrafficInputManager()
        now = time.time()
        with self.assertRaises(ValueError):
            mgr.ingest_camera_analysis(
                junction_id="INT_UNKNOWN",
                analysis_result=_sample_camera_result(),
                timestamp=now,
                now_epoch=now,
            )
        with self.assertRaises(ValueError) as ctx:
            mgr.ingest_camera_analysis(
                junction_id="INT_A",
                expected_junction_id="INT_B",
                analysis_result=_sample_camera_result(),
                timestamp=now,
                now_epoch=now,
            )
        self.assertIn("Junction ID mismatch", str(ctx.exception))

    def test_repeated_duplicate_observations_rejected(self):
        mgr = TrafficInputManager()
        now = time.time()
        res = _sample_camera_result()
        mgr.ingest_camera_analysis(
            junction_id="INT_B",
            analysis_result=res,
            timestamp=now,
            observation_id="obs_fixed_001",
            now_epoch=now,
        )
        with self.assertRaises(ValueError) as ctx:
            mgr.ingest_camera_analysis(
                junction_id="INT_B",
                analysis_result=res,
                timestamp=now,
                observation_id="obs_fixed_001",
                now_epoch=now,
            )
        self.assertIn("Duplicate", str(ctx.exception))

    def test_switching_sources_without_mixing_data(self):
        mgr = TrafficInputManager()
        now = time.time()
        mgr.ingest_camera_analysis(
            junction_id="INT_B",
            analysis_result=_sample_camera_result(),
            timestamp=now,
            now_epoch=now,
        )
        mgr.ingest_simulation_states([_sample_sim_state("INT_B", now, n_count=99)], now_epoch=now)

        # Camera mode returns ONLY camera counts (14), never simulation counts (99)
        mgr.set_active_source("camera")
        cam_obs = mgr.get_junction_observations("INT_B", now_epoch=now)
        self.assertEqual(cam_obs["source"], "camera")
        self.assertEqual(cam_obs["approaches"]["NORTH"]["vehicle_count"], 14)

        # Simulation mode returns ONLY simulation counts (99)
        mgr.set_active_source("simulation")
        sim_obs = mgr.get_junction_observations("INT_B", now_epoch=now)
        self.assertEqual(sim_obs["source"], "simulation")
        self.assertEqual(sim_obs["approaches"]["NORTH"]["vehicle_count"], 99)

        status = mgr.get_source_status(now_epoch=now)
        self.assertEqual(status["active_source"], "simulation")
        self.assertTrue(status["sources"]["camera"]["INT_B"]["available"])
        self.assertTrue(status["sources"]["simulation"]["INT_B"]["available"])

    def test_normalization_layer_latency_benchmark(self):
        mgr = TrafficInputManager()
        now = time.time()
        iterations = 100
        t0 = time.perf_counter()
        for i in range(iterations):
            mgr.ingest_simulation_states(
                [_sample_sim_state("INT_A", now + i * 0.001), _sample_sim_state("INT_B", now + i * 0.001)],
                now_epoch=now + i * 0.001,
            )
            mgr.get_all_observations(source="simulation", now_epoch=now + i * 0.001)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        per_cycle_ms = elapsed_ms / iterations
        print(f"\n[BENCHMARK] Normalized 2-junction ingest+read: {per_cycle_ms:.4f} ms/cycle ({iterations} cycles)")
        self.assertLess(per_cycle_ms, 50.0)


if __name__ == "__main__":
    unittest.main()
