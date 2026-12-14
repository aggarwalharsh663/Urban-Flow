"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Packaging, asset verification, localhost binding, and clean startup/shutdown tests.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import launch_app
import build_setup_exe


class TestReleasePackagingAndLauncher(unittest.TestCase):
    def test_critical_assets_and_yolo_weights_present(self):
        ok, missing = launch_app.verify_critical_assets()
        self.assertTrue(ok, f"Missing critical release assets: {missing}")

    def test_no_public_host_exposure_in_launcher_or_simulator(self):
        launch_src = (ROOT_DIR / "launch_app.py").read_text(encoding="utf-8")
        sim_src = (ROOT_DIR / "simulator" / "main" / "game.py").read_text(encoding="utf-8")
        self.assertIn("127.0.0.1", launch_src)
        self.assertNotIn("0.0.0.0", launch_src)
        self.assertIn("127.0.0.1", sim_src)
        self.assertNotIn("0.0.0.0", sim_src)

    def test_exclusion_rules_protect_tokens_and_runtime_uploads(self):
        self.assertTrue(build_setup_exe.is_excluded("backend/.urban_flow_token"))
        self.assertTrue(build_setup_exe.is_excluded("backend/uploads/sample.mp4"))
        self.assertTrue(build_setup_exe.is_excluded("backend/reports/r1.json"))
        self.assertTrue(build_setup_exe.is_excluded("simulator/data/clips/clip_1/north.mp4"))
        self.assertFalse(build_setup_exe.is_excluded("simulator/main/game.py"))
        self.assertFalse(build_setup_exe.is_excluded("backend/yolov8n.pt"))

    def test_bundled_simulator_clean_start_health_and_graceful_stop(self):
        sim_entry = ROOT_DIR / "simulator" / "main" / "game.py"
        port = 18765
        proc = subprocess.Popen(
            [sys.executable, str(sim_entry), "--no-browser", "--port", str(port)],
            cwd=str(ROOT_DIR / "simulator"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            from sim_bridge_contracts import get_or_create_bridge_token
            tok = get_or_create_bridge_token()
            healthy = False
            for _ in range(40):
                try:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/v1/bridge/health",
                        headers={"X-UrbanFlow-Bridge-Token": tok},
                    )
                    with urllib.request.urlopen(req, timeout=0.5) as resp:
                        if resp.status == 200:
                            healthy = True
                            break
                except Exception:
                    time.sleep(0.15)
            self.assertTrue(healthy, "Bundled simulator did not pass health check")
        finally:
            proc.terminate()
            proc.wait(timeout=5.0)
        self.assertIsNotNone(proc.poll(), "Simulator did not terminate cleanly")


if __name__ == "__main__":
    unittest.main()
