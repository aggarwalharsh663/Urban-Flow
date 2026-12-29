"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Tests for secure localhost communication interface between Urban Flow and TrafficSimulation.
"""
from __future__ import annotations

import hmac
import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from sim_bridge_client import SimBridgeClient
from sim_bridge_contracts import (
    SCHEMA_VERSION,
    BoundedMessageStore,
    assert_localhost_url,
    new_message_id,
    validate_emergency_event,
    validate_junction_state,
    validate_platoon_event,
    validate_signal_decision,
)


def _make_valid_junction_state(ts: float | None = None) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "junction_id": "INT_B",
        "timestamp": ts or time.time(),
        "vehicle_counts_by_approach": {"NORTH": 4, "SOUTH": 3, "EAST": 2, "WEST": 1},
        "queue_lengths_by_approach": {"NORTH": 2, "SOUTH": 1, "EAST": 0, "WEST": 0},
        "average_speed_by_approach": {"NORTH": 8.5, "SOUTH": 9.2, "EAST": 12.0, "WEST": 11.4},
        "current_signal_phase": "NORTH GREEN",
        "remaining_phase_time": 9.5,
    }


class TestSimBridgeContractsAndClient(unittest.TestCase):
    def test_localhost_only_enforcement(self):
        self.assertEqual(assert_localhost_url("http://127.0.0.1:8765/"), "http://127.0.0.1:8765")
        self.assertEqual(assert_localhost_url("http://localhost:8765"), "http://localhost:8765")
        with self.assertRaises(ValueError):
            SimBridgeClient(base_url="https://example.com:8765")
        with self.assertRaises(ValueError):
            SimBridgeClient(base_url="http://192.168.1.50:8765")

    def test_valid_and_invalid_messages_and_unknown_junction(self):
        now = time.time()
        valid_state = _make_valid_junction_state(now)
        ok, err = validate_junction_state(valid_state, ("INT_A", "INT_B", "INT_C"), now_epoch=now)
        self.assertTrue(ok, err)

        # Unknown junction
        bad_j = dict(valid_state, junction_id="INT_Z")
        ok2, err2 = validate_junction_state(bad_j, ("INT_A", "INT_B", "INT_C"), now_epoch=now)
        self.assertFalse(ok2)
        self.assertIn("Unknown junction_id", err2)

        # Malformed timestamp & bad schema
        bad_ts = dict(valid_state, timestamp="not-a-timestamp")
        ok3, _ = validate_junction_state(bad_ts, ("INT_A", "INT_B"), now_epoch=now)
        self.assertFalse(ok3)

        bad_ver = dict(valid_state, schema_version="9.9.9")
        ok4, _ = validate_junction_state(bad_ver, ("INT_A", "INT_B"), now_epoch=now)
        self.assertFalse(ok4)

    def test_duplicate_and_delayed_messages(self):
        now = time.time()
        store = BoundedMessageStore(max_size=32)
        mid = new_message_id("sig")
        self.assertTrue(store.check_and_record(mid))
        self.assertFalse(store.check_and_record(mid))  # Duplicate rejected

        # Delayed / stale signal decision (> 15s old)
        stale_decision = {
            "schema_version": SCHEMA_VERSION,
            "message_id": new_message_id("sig"),
            "junction_id": "INT_B",
            "approach": "NORTH",
            "proposed_phase": "GREEN",
            "proposed_green_duration": 12.0,
            "decision_reason": "Queue clearance",
            "decision_timestamp": now - 45.0,
        }
        ok, err = validate_signal_decision(stale_decision, ("INT_A", "INT_B"), now_epoch=now)
        self.assertFalse(ok)
        self.assertIn("Stale/delayed", err)

    def test_platoon_and_emergency_contracts(self):
        now = time.time()
        platoon = {
            "schema_version": SCHEMA_VERSION,
            "message_id": new_message_id("plt"),
            "source_junction": "INT_A",
            "destination_junction": "INT_B",
            "release_time": now,
            "estimated_vehicle_count": 6,
            "estimated_speed_mps": 13.5,
            "travel_distance_m": 120.0,
            "estimated_arrival_time": now + 9.0,
        }
        ok_p, err_p = validate_platoon_event(platoon, ("INT_A", "INT_B", "INT_C"), now_epoch=now)
        self.assertTrue(ok_p, err_p)

        emg = {
            "schema_version": SCHEMA_VERSION,
            "message_id": new_message_id("emg"),
            "emergency_id": "EMG-101",
            "vehicle_type": "Ambulance",
            "source_junction": "INT_A",
            "destination_route": ["INT_A", "INT_B", "INT_C"],
            "approach": "NORTH",
            "estimated_arrival_time": now + 5.0,
            "confidence": 0.94,
            "confirmation_status": "CONFIRMED",
        }
        ok_e, err_e = validate_emergency_event(emg, ("INT_A", "INT_B", "INT_C"), now_epoch=now)
        self.assertTrue(ok_e, err_e)

    def test_disconnection_reconnection_and_unauthorized_request(self):
        expected_token = "secret-local-bridge-token"
        server_state = {"conflict_active": True}

        class MockSimHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _check_auth(self):
                tok = self.headers.get("X-UrbanFlow-Bridge-Token", "")
                if not hmac.compare_digest(tok, expected_token):
                    self.send_response(401)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"ok": False, "msg": "Unauthorized"}).encode("utf-8"))
                    return False
                return True

            def do_GET(self):
                if not self._check_auth():
                    return
                if self.path == "/api/v1/bridge/health":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"ok": True, "schema_version": SCHEMA_VERSION}).encode("utf-8"))
                    return
                if self.path == "/api/v1/bridge/junctions":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps({"ok": True, "junctions": [_make_valid_junction_state()]}).encode("utf-8")
                    )

            def do_POST(self):
                # Unread data makes Windows cut the connection, sometimes before the client has the answer
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if not self._check_auth():
                    return
                if self.path == "/api/v1/bridge/signal-decision" and server_state["conflict_active"]:
                    self.send_response(422)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps({"ok": False, "msg": "Unsafe signal transition"}).encode("utf-8")
                    )

        # Start mock server on an ephemeral localhost port
        srv = ThreadingHTTPServer(("127.0.0.1", 0), MockSimHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()

        try:
            # Unauthorized request (wrong token) -> 401
            unauth_client = SimBridgeClient(base_url=f"http://127.0.0.1:{port}", token="wrong-token")
            code_u, _ = unauth_client.check_health()
            self.assertEqual(code_u, 401)

            # Authorized client -> CONNECTED
            client = SimBridgeClient(base_url=f"http://127.0.0.1:{port}", token=expected_token)
            code_h, body_h = client.check_health()
            self.assertEqual(code_h, 200)
            self.assertTrue(body_h["bridge_health"]["connected"])

            # Valid state message
            code_j, body_j = client.get_junction_states(("INT_A", "INT_B", "INT_C"))
            self.assertEqual(code_j, 200)
            self.assertEqual(body_j["junctions"][0]["junction_id"], "INT_B")

            # Invalid signal transition rejected by simulator safety check (422)
            code_s, body_s = client.submit_signal_decision({
                "schema_version": SCHEMA_VERSION,
                "message_id": new_message_id("sig"),
                "junction_id": "INT_B",
                "approach": "NORTH",
                "proposed_phase": "GREEN",
                "proposed_green_duration": 10.0,
                "decision_reason": "Test safety",
                "decision_timestamp": time.time(),
            })
            self.assertEqual(code_s, 422)
            self.assertIn("Unsafe signal transition", body_s["msg"])
        finally:
            srv.shutdown()
            srv.server_close()

        # Simulator disconnected -> graceful 503 + DISCONNECTED health state
        code_d, _ = client.check_health()
        self.assertEqual(code_d, 503)
        self.assertEqual(client.get_health_status()["status"], "DISCONNECTED")

        # Reconnection -> start a new server on same port and verify recovery
        srv2 = ThreadingHTTPServer(("127.0.0.1", port), MockSimHandler)
        t2 = threading.Thread(target=srv2.serve_forever, daemon=True)
        t2.start()
        try:
            code_r, body_r = client.check_health()
            self.assertEqual(code_r, 200)
            self.assertEqual(body_r["bridge_health"]["status"], "CONNECTED")
            self.assertEqual(body_r["bridge_health"]["consecutive_failures"], 0)
        finally:
            srv2.shutdown()
            srv2.server_close()


if __name__ == "__main__":
    unittest.main()
