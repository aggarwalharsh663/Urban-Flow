"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Original Author & Sole Intellectual Property Owner: Urban Flow
Any additions, modifications, or contributed files to this project automatically
and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Resilient, localhost-only HTTP bridge client with health monitoring and reconnection.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Iterable, Optional, Tuple

from sim_bridge_contracts import (
    SCHEMA_VERSION,
    VALID_CONTROL_ACTIONS,
    assert_localhost_url,
    get_or_create_bridge_token,
    validate_emergency_event,
    validate_junction_state,
    validate_platoon_event,
    validate_signal_decision,
)


class SimBridgeClient:
    """Localhost-only client for communicating with the 3D TrafficSimulation server."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8765",
        timeout: float = 1.5,
        token: Optional[str] = None,
    ) -> None:
        self.base_url = assert_localhost_url(base_url)
        self.timeout = max(0.2, min(10.0, float(timeout)))
        self._token = get_or_create_bridge_token() if token is None else str(token)
        self._lock = threading.Lock()
        self._health: Dict[str, Any] = {
            "status": "DISCONNECTED",
            "connected": False,
            "consecutive_failures": 0,
            "reconnect_attempts": 0,
            "last_success_at": None,
            "last_error": None,
            "last_latency_ms": None,
            "schema_version": SCHEMA_VERSION,
        }

    def get_health_status(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._health)

    def _record_success(self, latency_ms: float) -> None:
        with self._lock:
            self._health["status"] = "CONNECTED"
            self._health["connected"] = True
            self._health["consecutive_failures"] = 0
            self._health["last_success_at"] = time.time()
            self._health["last_error"] = None
            self._health["last_latency_ms"] = round(latency_ms, 2)

    def _record_failure(self, err_msg: str) -> None:
        with self._lock:
            self._health["status"] = "DISCONNECTED"
            self._health["connected"] = False
            self._health["consecutive_failures"] += 1
            self._health["reconnect_attempts"] += 1
            self._health["last_error"] = err_msg

    def _request(self, method: str, path: str, payload: Optional[dict] = None) -> Tuple[int, dict]:
        url = f"{self.base_url}{path}"
        headers = {
            "Accept": "application/json",
            "Origin": self.base_url,
        }
        if self._token:
            headers["X-UrbanFlow-Bridge-Token"] = self._token

        data: Optional[bytes] = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                body = json.loads(raw) if raw else {}
                self._record_success((time.perf_counter() - t0) * 1000.0)
                return resp.status, body
        except urllib.error.HTTPError as he:
            try:
                body = json.loads(he.read().decode("utf-8"))
            except Exception:
                body = {"ok": False, "msg": str(he)}
            # Server responded over localhost; connection is alive even if request was rejected (4xx)
            if he.code < 500:
                self._record_success((time.perf_counter() - t0) * 1000.0)
            else:
                self._record_failure(body.get("msg", f"HTTP {he.code}"))
            return he.code, body
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            msg = f"Simulator unreachable: {exc}"
            self._record_failure(msg)
            return 503, {"ok": False, "connected": False, "msg": msg}

    def check_health(self) -> Tuple[int, dict]:
        code, body = self._request("GET", "/api/v1/bridge/health")
        return code, {"bridge_health": self.get_health_status(), **body}

    def get_state(self) -> Tuple[int, dict]:
        return self._request("GET", "/api/state")

    def get_junction_states(
        self, valid_junctions: Optional[Iterable[str]] = None
    ) -> Tuple[int, dict]:
        code, body = self._request("GET", "/api/v1/bridge/junctions")
        if code != 200:
            return code, body
        junctions = body.get("junctions", [])
        if valid_junctions is not None:
            vset = set(valid_junctions)
            for item in junctions:
                ok, err = validate_junction_state(item, vset)
                if not ok:
                    return 502, {"ok": False, "msg": f"Invalid junction state from simulator: {err}"}
        return 200, body

    def get_metrics(self) -> Tuple[int, dict]:
        return self._request("GET", "/api/v1/bridge/metrics")

    def submit_signal_decision(
        self,
        decision: dict,
        valid_junctions: Iterable[str] = ("INT_A", "INT_B", "INT_C", "INT_D"),
    ) -> Tuple[int, dict]:
        ok, err = validate_signal_decision(decision, valid_junctions, now_epoch=time.time())
        if not ok:
            return 400, {"ok": False, "msg": err}
        return self._request("POST", "/api/v1/bridge/signal-decision", decision)

    def send_platoon_event(
        self,
        event: dict,
        valid_junctions: Iterable[str] = ("INT_A", "INT_B", "INT_C", "INT_D"),
    ) -> Tuple[int, dict]:
        ok, err = validate_platoon_event(event, valid_junctions, now_epoch=time.time())
        if not ok:
            return 400, {"ok": False, "msg": err}
        return self._request("POST", "/api/v1/bridge/platoon", event)

    def send_emergency_event(
        self,
        event: dict,
        valid_junctions: Iterable[str] = ("INT_A", "INT_B", "INT_C", "INT_D"),
    ) -> Tuple[int, dict]:
        ok, err = validate_emergency_event(event, valid_junctions, now_epoch=time.time())
        if not ok:
            return 400, {"ok": False, "msg": err}
        return self._request("POST", "/api/v1/bridge/emergency", event)

    def control_simulation(self, action: str) -> Tuple[int, dict]:
        act = str(action or "").strip().lower()
        if act not in VALID_CONTROL_ACTIONS:
            return 400, {"ok": False, "msg": f"Invalid control action: {action}"}
        return self._request("POST", "/api/v1/bridge/control", {"action": act})
