"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Security & framing tests for 3D simulator iframe / CSP integration.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
SIM_DIR = ROOT_DIR / "simulator"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sim_bridge_client import SimBridgeClient


class TestIframeCspAndFramingSecurity(unittest.TestCase):
    def test_urbanflow_backend_and_electron_csp_allow_only_exact_simulator_origin(self):
        main_py = (BACKEND_DIR / "main.py").read_text(encoding="utf-8")
        self.assertIn("frame-src 'self' http://127.0.0.1:8765 http://localhost:8765;", main_py)
        # Only the app's own VIT simulation page may be framed, and only by the app itself.
        self.assertIn('is_vit_sim = request.url.path.startswith("/vit-sim/")', main_py)
        self.assertIn('response.headers["X-Frame-Options"] = "SAMEORIGIN" if is_vit_sim else "DENY"', main_py)

        electron_js = (ROOT_DIR / "frontend" / "electron" / "main.cjs").read_text(encoding="utf-8")
        self.assertIn("frame-src 'self' http://127.0.0.1:8765;", electron_js)
        self.assertIn("frame-ancestors 'none';", electron_js)

    def test_simulator_html_vs_api_framing_headers_and_origin_enforcement(self):
        sys.path.insert(0, str(SIM_DIR))
        spec = importlib.util.spec_from_file_location("sim_game_sec", str(SIM_DIR / "main" / "game.py"))
        sim_game = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sim_game)
        from simulation.simulator import TrafficSimulator

        with tempfile.TemporaryDirectory() as tmp:
            sim_game.SIM = TrafficSimulator(tmp)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), sim_game.GameHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()

            try:
                # 1. HTML root allows ONLY approved Urban Flow origins, no wildcard ports, no X-Frame-Options: DENY
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2.0) as resp:
                    self.assertEqual(resp.status, 200)
                    csp = resp.headers.get("Content-Security-Policy", "")
                    xfo = resp.headers.get("X-Frame-Options")
                    self.assertIsNone(xfo)
                    self.assertIn("frame-ancestors", csp)
                    self.assertNotIn("*", csp)
                    self.assertIn("http://127.0.0.1:8000", csp)
                    self.assertIn("http://127.0.0.1:5174", csp)
                    self.assertIn("app://urbanflow", csp)
                    self.assertNotIn("https://evil.example", csp)
                    self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")

                # 2. API routes retain X-Frame-Options: DENY and Cache-Control: no-store (authenticated)
                auth_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/bridge/health",
                    headers={"X-UrbanFlow-Bridge-Token": sim_game.BRIDGE_TOKEN},
                )
                with urllib.request.urlopen(auth_req, timeout=2.0) as api_resp:
                    self.assertEqual(api_resp.status, 200)
                    self.assertEqual(api_resp.headers.get("X-Frame-Options"), "DENY")
                    self.assertEqual(api_resp.headers.get("Cache-Control"), "no-store")
                    self.assertEqual(api_resp.headers.get("X-Content-Type-Options"), "nosniff")

                # 3. Cross-origin POST to simulator API is still blocked (403)
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/v1/bridge/control",
                    data=json.dumps({"action": "pause"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=2.0)
                self.assertEqual(ctx.exception.code, 403)

                # 4. Bridge client connects cleanly
                client = SimBridgeClient(base_url=f"http://127.0.0.1:{port}", timeout=1.5)
                c1, b1 = client.check_health()
                self.assertEqual(c1, 200)
                self.assertTrue(b1["bridge_health"]["connected"])
            finally:
                srv.shutdown()
                srv.server_close()

            # 5. Disconnect handled gracefully
            c_down, _ = client.check_health()
            self.assertEqual(c_down, 503)
            self.assertEqual(client.get_health_status()["status"], "DISCONNECTED")


if __name__ == "__main__":
    unittest.main()
