"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Tests for mandatory shared-secret bridge authentication between Urban Flow and TrafficSimulation.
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
from sim_bridge_contracts import (
    BRIDGE_TOKEN_ENV,
    get_or_create_bridge_token,
    rotate_bridge_token,
)


class TestMandatoryBridgeAuthentication(unittest.TestCase):
    def test_token_provisioning_rotation_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tok_file = Path(tmp) / "sec" / ".bridge_token"
            old_env = os.environ.pop(BRIDGE_TOKEN_ENV, None)
            try:
                tok1 = get_or_create_bridge_token(token_path=tok_file)
                self.assertGreaterEqual(len(tok1), 32)
                self.assertEqual(get_or_create_bridge_token(token_path=tok_file), tok1)

                # Rotation produces a new cryptographically random token
                tok2 = rotate_bridge_token(token_path=tok_file)
                self.assertNotEqual(tok1, tok2)
                self.assertEqual(get_or_create_bridge_token(token_path=tok_file), tok2)

                # Corrupted/malformed stored token fails closed (no unauthenticated fallback)
                tok_file.write_text("short", encoding="utf-8")
                with self.assertRaises(ValueError):
                    get_or_create_bridge_token(token_path=tok_file)

                # Malformed env token fails closed
                os.environ[BRIDGE_TOKEN_ENV] = "bad"
                with self.assertRaises(ValueError):
                    get_or_create_bridge_token(token_path=tok_file)
            finally:
                if old_env is not None:
                    os.environ[BRIDGE_TOKEN_ENV] = old_env
                else:
                    os.environ.pop(BRIDGE_TOKEN_ENV, None)

    def test_mandatory_auth_enforcement_spoofing_and_restart_rotation(self):
        sys.path.insert(0, str(SIM_DIR))
        spec = importlib.util.spec_from_file_location("sim_game_auth", str(SIM_DIR / "main" / "game.py"))
        sim_game = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sim_game)
        from simulation.simulator import TrafficSimulator

        with tempfile.TemporaryDirectory() as tmp:
            tok_file = Path(tmp) / ".bridge_token"
            tok_v1 = get_or_create_bridge_token(token_path=tok_file)
            sim_game.SIM = TrafficSimulator(tmp)
            sim_game.BRIDGE_TOKEN = tok_v1

            srv = ThreadingHTTPServer(("127.0.0.1", 0), sim_game.GameHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()

            try:
                base = f"http://127.0.0.1:{port}"

                # 1. Valid token -> 200
                valid_client = SimBridgeClient(base_url=base, token=tok_v1)
                c_ok, b_ok = valid_client.check_health()
                self.assertEqual(c_ok, 200)
                self.assertTrue(b_ok["bridge_health"]["connected"])

                # 2. Missing token (with spoofed localhost Origin!) -> 401
                req_missing = urllib.request.Request(
                    f"{base}/api/v1/bridge/control",
                    data=json.dumps({"action": "pause"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": base},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_m:
                    urllib.request.urlopen(req_missing, timeout=2.0)
                self.assertEqual(ctx_m.exception.code, 401)

                # 3. Empty token -> 401
                empty_client = SimBridgeClient(base_url=base, token="")
                c_empty, _ = empty_client.check_health()
                self.assertEqual(c_empty, 401)

                # 4. Invalid token -> 401
                bad_client = SimBridgeClient(base_url=base, token="wrong-token-value-12345678901234567890")
                c_bad, _ = bad_client.check_health()
                self.assertEqual(c_bad, 401)

                # 5. Simulate token rotation / restart -> old token rejected (401), new token accepted (200)
                tok_v2 = rotate_bridge_token(token_path=tok_file)
                sim_game.BRIDGE_TOKEN = tok_v2

                c_stale, _ = valid_client.check_health()
                self.assertEqual(c_stale, 401)

                rotated_client = SimBridgeClient(base_url=base, token=tok_v2)
                c_new, _ = rotated_client.check_health()
                self.assertEqual(c_new, 200)

                # 6. Server-side corrupted token fails closed (503)
                sim_game.BRIDGE_TOKEN = ""
                c_fc, _ = rotated_client.check_health()
                self.assertEqual(c_fc, 503)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
