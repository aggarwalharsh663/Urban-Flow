"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Original Author & Sole Intellectual Property Owner: Urban Flow
Any additions, modifications, or contributed files to this project automatically
and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Resilient, localhost-only HTTP bridge client with health monitoring and reconnection.

This is the only way from the backend to the simulator (FH-2). OPERATIONS lists everything it can do. The bridge
token proves who is calling; no Origin header is sent, because that proves nothing. Answers are limited in size and
time. The calls block, so async endpoints run them in a worker thread.
"""
from __future__ import annotations

import http.client
import json
import logging
import re
import socket
import threading
import time
from typing import Any, Callable, Dict, Iterable, NamedTuple, Optional, Tuple
from urllib.parse import urlparse

from sim_bridge_contracts import (
    SCHEMA_VERSION,
    VALID_CONTROL_ACTIONS,
    assert_localhost_url,
    create_sim_login_code,
    get_or_create_bridge_token,
    validate_emergency_event,
    validate_junction_state,
    validate_platoon_event,
    validate_signal_decision,
)

logger = logging.getLogger("urban_flow.sim_bridge")

MAX_RESPONSE_BYTES = 4 * 1024 * 1024  # a full state with 200 vehicles has well below 1 MB
MAX_PARALLEL = 8  # a slow simulator must not use up the worker threads of the whole backend
JUNCTIONS = ("INT_A", "INT_B", "INT_C", "INT_D")
READ, CONTROL = "read", "inference:write"  # the scopes of security_config


class Operation(NamedTuple):
    method: str
    path: str
    scope: str  # what the user of the backend needs
    check: Optional[Callable] = None  # detailed check of a message


OPERATIONS: Dict[str, Operation] = {
    "state": Operation("GET", "/api/state", READ),
    "health": Operation("GET", "/api/v1/bridge/health", READ),
    "junctions": Operation("GET", "/api/v1/bridge/junctions", READ),
    "metrics": Operation("GET", "/api/v1/bridge/metrics", READ),
    "corridor": Operation("POST", "/api/corridor", CONTROL),
    "select_junction": Operation("POST", "/api/select_junction", CONTROL),
    "signal_mode": Operation("POST", "/api/signal_mode", CONTROL),
    "scenario": Operation("POST", "/api/scenario", CONTROL),
    "signal_decision": Operation("POST", "/api/v1/bridge/signal-decision", CONTROL, validate_signal_decision),
    "platoon": Operation("POST", "/api/v1/bridge/platoon", CONTROL, validate_platoon_event),
    "emergency": Operation("POST", "/api/v1/bridge/emergency", CONTROL, validate_emergency_event),
    "control": Operation("POST", "/api/v1/bridge/control", CONTROL),
}


KEY_RETRY_SECONDS = 10.0
KEY_MISSING = "The key for the simulator could not be read or saved. The reason is in the log of Urban Flow."


class KeyUnavailable(RuntimeError):
    """There is no usable bridge token at the moment."""


class BadAnswer(Exception):
    """The simulator answered with something that is not a small JSON object."""


def _no_constants(_name: str) -> None:
    raise ValueError("NaN and Infinity are not valid JSON")


def _safe_message(body: dict, status: int) -> str:
    """The simulator's own explanation, if it is short and cannot contain a path or other internals."""
    text = body.get("msg")
    if status in (400, 404, 409, 422, 429) and isinstance(text, str) and re.fullmatch(r"[^\\/\x00-\x1f]{1,300}", text):
        return text
    return "The simulator refused the request"


class SimBridgeClient:
    """Localhost-only client for communicating with the 3D TrafficSimulation server."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8765",
        timeout: float = 1.5,
        token: Optional[str] = None,
    ) -> None:
        self.base_url = assert_localhost_url(base_url)
        self.timeout = max(0.2, min(10.0, float(timeout)))  # for connecting, and for each wait for data
        self.total_timeout = 3 * self.timeout  # for everything, also if data keeps trickling in
        self._slots = threading.BoundedSemaphore(MAX_PARALLEL)
        self._lock = threading.Lock()
        self._key_lock = threading.Lock()
        self._key_retry_at = 0.0
        self._token = None if token is None else str(token)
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

        self._have_key()

    def _have_key(self) -> bool:
        """
        A key that cannot be read or saved switches off the simulator, not the whole backend (FL-3). Nothing is sent
        without a key, and it is tried again from time to time.
        """
        with self._key_lock:
            if self._token is None and time.monotonic() >= self._key_retry_at:
                try:
                    self._token = get_or_create_bridge_token()
                except (ValueError, RuntimeError) as exc:
                    self._key_retry_at = time.monotonic() + KEY_RETRY_SECONDS
                    logger.error(
                        "The simulator cannot be used: %s. A damaged key file is replaced by "
                        "'python session_auth.py rotate-simulator-key'.", exc
                    )
                    self._record_failure(KEY_MISSING)
            return self._token is not None

    def auth_headers(self) -> Dict[str, str]:
        return {"X-UrbanFlow-Bridge-Token": self._token} if self._token else {}

    def page_url(self, role: str = "operator") -> str:
        """Address that signs one browser tab in to the simulator page with this role."""
        if not self._have_key():
            raise KeyUnavailable(KEY_MISSING)
        return f"{self.base_url}/#login={create_sim_login_code(self._token, role)}"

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

    def _exchange(self, method: str, path: str, payload: Optional[dict]) -> Tuple[int, dict]:
        """One request. http.client follows no redirects and uses no proxy, so the token stays on this computer."""
        headers = {"Accept": "application/json", "Connection": "close", **self.auth_headers()}
        data: Optional[bytes] = None
        if payload is not None:
            data = json.dumps(payload, allow_nan=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        address = urlparse(self.base_url)
        conn = http.client.HTTPConnection(address.hostname, address.port or 80, timeout=self.timeout)
        expired = threading.Event()
        watchdog = None
        try:
            conn.connect()
            sock = conn.sock

            def stop() -> None:
                expired.set()
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            watchdog = threading.Timer(self.total_timeout, stop)
            watchdog.daemon = True
            watchdog.start()
            conn.request(method, path, body=data, headers=headers)
            with conn.getresponse() as resp:
                if resp.length is not None and resp.length > MAX_RESPONSE_BYTES:
                    raise BadAnswer("too large")
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise BadAnswer("too large")
                if expired.is_set():
                    raise TimeoutError("total time exceeded")
                if resp.length:  # what is still missing according to Content-Length
                    raise BadAnswer("cut short")
                if resp.headers.get_content_type() != "application/json":
                    raise BadAnswer("not JSON")
                try:
                    body = json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
                except (ValueError, RecursionError):
                    raise BadAnswer("invalid JSON") from None
                if not isinstance(body, dict) or resp.status < 200 or 300 <= resp.status < 400:
                    raise BadAnswer("unexpected answer")
                return resp.status, body
        finally:
            if watchdog is not None:
                watchdog.cancel()
            conn.close()

    def call(self, operation: str, payload: Optional[dict] = None, valid_junctions: Iterable[str] = JUNCTIONS) -> Tuple[int, dict]:
        """
        Run one of the OPERATIONS. Returns (status, body) and raises only for mistakes in our own code. The body of a
        refused request has the fields ok, connected and msg; msg is safe to show to the user.
        """
        op = OPERATIONS.get(operation)
        if op is None or (op.method == "GET") != (payload is None):
            raise ValueError(f"Not an operation of the simulator: {operation!r}")
        if op.check is not None:
            ok, err = op.check(payload, valid_junctions, now_epoch=time.time())
            if not ok:
                return 400, {"ok": False, "msg": err[:300]}
        if not self._have_key():
            return 503, {"ok": False, "connected": False, "msg": KEY_MISSING}
        if not self._slots.acquire(timeout=0.5):
            return 503, {"ok": False, "connected": True, "msg": "The simulator is busy"}
        t0 = time.perf_counter()
        try:
            code, body = self._exchange(op.method, op.path, payload)
        except BadAnswer as exc:
            logger.warning("Unusable answer of the simulator for %s: %s", operation, exc)
            self._record_failure("Invalid answer from the simulator")
            return 502, {"ok": False, "connected": False, "msg": "Invalid answer from the simulator"}
        except (OSError, http.client.HTTPException) as exc:
            # The reason can contain addresses and system details: log it, do not send it on
            logger.info("Simulator request failed: %s", exc)
            self._record_failure("Simulator unreachable")
            return 503, {"ok": False, "connected": False, "msg": "Simulator unreachable"}
        finally:
            self._slots.release()
        if code < 400:
            self._record_success((time.perf_counter() - t0) * 1000.0)
            return code, body
        message = _safe_message(body, code)
        # The connection is alive even if the simulator refused the request (4xx)
        if code < 500:
            self._record_success((time.perf_counter() - t0) * 1000.0)
        else:
            self._record_failure(message)
        return code, {"ok": False, "connected": code < 500, "msg": message}

    def check_health(self) -> Tuple[int, dict]:
        code, body = self.call("health")
        return code, {"bridge_health": self.get_health_status(), **body}

    def get_state(self) -> Tuple[int, dict]:
        return self.call("state")

    def get_junction_states(self, valid_junctions: Optional[Iterable[str]] = None) -> Tuple[int, dict]:
        code, body = self.call("junctions")
        if code != 200:
            return code, body
        junctions = body.get("junctions", [])
        if not isinstance(junctions, list):
            return 502, {"ok": False, "msg": "Invalid answer from the simulator"}
        if valid_junctions is not None:
            vset = set(valid_junctions)
            for item in junctions:
                ok, err = validate_junction_state(item, vset)
                if not ok:
                    logger.warning("Invalid junction state from the simulator: %s", err)
                    return 502, {"ok": False, "msg": "Invalid junction state from simulator"}
        return 200, body

    def get_metrics(self) -> Tuple[int, dict]:
        return self.call("metrics")

    def submit_signal_decision(self, decision: dict, valid_junctions: Iterable[str] = JUNCTIONS) -> Tuple[int, dict]:
        return self.call("signal_decision", decision, valid_junctions)

    def send_platoon_event(self, event: dict, valid_junctions: Iterable[str] = JUNCTIONS) -> Tuple[int, dict]:
        return self.call("platoon", event, valid_junctions)

    def send_emergency_event(self, event: dict, valid_junctions: Iterable[str] = JUNCTIONS) -> Tuple[int, dict]:
        return self.call("emergency", event, valid_junctions)

    def control_simulation(self, action: str) -> Tuple[int, dict]:
        act = str(action or "").strip().lower()
        if act not in VALID_CONTROL_ACTIONS:
            return 400, {"ok": False, "msg": "Invalid control action"}
        return self.call("control", {"action": act})
