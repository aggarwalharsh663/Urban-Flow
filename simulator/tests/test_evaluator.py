# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Automated tests for the 4-mode experimental evaluation framework."""
import csv
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from simulation.evaluator import (
    EVALUATION_MODES,
    METRIC_KEYS,
    ExperimentSpec,
    find_coordination_regressions,
    run_evaluation_suite,
    run_single_trial,
)


class TestEvaluationFramework(unittest.TestCase):
    def test_repeatable_fixed_seed_and_fair_demand(self):
        exp = ExperimentSpec(
            name="seed_repeat_3j",
            scenario_id="corridor_low",
            num_junctions=3,
            spacing=120.0,
            duration_seconds=5.0,
        )
        r1 = run_single_trial(exp, "fixed", trial_seed=42)
        r2 = run_single_trial(exp, "fixed", trial_seed=42)
        self.assertEqual(r1["avg_delay"], r2["avg_delay"])
        self.assertEqual(r1["total_stops"], r2["total_stops"])
        self.assertEqual(r1["max_queue"], r2["max_queue"])
        self.assertTrue(r1["logic_verified"])

    def test_all_four_modes_and_exports_across_corridors(self):
        experiments = [
            ExperimentSpec(
                name="low_3j",
                scenario_id="corridor_low",
                num_junctions=3,
                duration_seconds=6.0,
                inject_ambulance=True,
            ),
            ExperimentSpec(
                name="heavy_4j_custom_mix",
                scenario_id="corridor_heavy",
                num_junctions=4,
                duration_seconds=6.0,
                custom_rates={
                    "NORTH": {"CAR": 30, "BIKE": 40, "BUS": 8, "TRUCK": 10, "EMERGENCY": 0},
                    "SOUTH": {"CAR": 25, "BIKE": 30, "BUS": 6, "TRUCK": 8, "EMERGENCY": 0},
                    "EAST": {"CAR": 35, "BIKE": 15, "BUS": 4, "TRUCK": 6, "EMERGENCY": 0},
                    "WEST": {"CAR": 35, "BIKE": 15, "BUS": 4, "TRUCK": 6, "EMERGENCY": 0},
                },
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = run_evaluation_suite(experiments, tmp, trials_per_mode=2, base_seed=1000)

            self.assertTrue(os.path.isfile(out["raw_csv_path"]))
            self.assertTrue(os.path.isfile(out["summary_csv_path"]))
            self.assertTrue(os.path.isfile(out["json_path"]))
            self.assertTrue(os.path.isfile(out["svg_path"]))
            self.assertTrue(os.path.isfile(out["md_path"]))

            # 2 experiments * 2 trials * 4 modes = 16 raw rows
            self.assertEqual(len(out["raw_trials"]), 16)
            for row in out["raw_trials"]:
                self.assertTrue(row["logic_verified"])
                for k in METRIC_KEYS:
                    self.assertIn(k, row)

            # Summary has mean & std for all 4 modes
            for exp_name in ("low_3j", "heavy_4j_custom_mix"):
                for mode in EVALUATION_MODES:
                    st = out["summary"][exp_name][mode]
                    self.assertEqual(st["trials"], 2)
                    self.assertTrue(st["all_verified"])
                    self.assertIn("mean", st["avg_delay"])
                    self.assertIn("std", st["avg_delay"])

            # Verify JSON & CSV readability
            with open(out["json_path"], "r", encoding="utf-8") as jf:
                jdata = json.load(jf)
            self.assertEqual(len(jdata["raw_trials"]), 16)

            with open(out["raw_csv_path"], "r", encoding="utf-8") as cf:
                rows = list(csv.DictReader(cf))
            self.assertEqual(len(rows), 16)

    def test_regression_detector_reports_worse_coordination(self):
        fake_summary = {
            "cross_heavy": {
                "fixed": {"avg_delay": {"mean": 5.0}, "cross_traffic_delay": {"mean": 4.0}},
                "independent_adaptive": {"avg_delay": {"mean": 4.5}, "cross_traffic_delay": {"mean": 3.5}},
                "coordinated": {"avg_delay": {"mean": 6.2}, "cross_traffic_delay": {"mean": 7.8}},
            }
        }
        notes = find_coordination_regressions(fake_summary)
        self.assertEqual(len(notes), 2)
        self.assertIn("cross_traffic_delay", notes[0])
        self.assertIn("avg_delay", notes[1])


if __name__ == "__main__":
    unittest.main()
