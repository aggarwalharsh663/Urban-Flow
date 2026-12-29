# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""TRAFFIC COMMAND: Urban Flow — Main game server & simulation loop."""
from __future__ import annotations
import argparse
import base64
import binascii
from collections import defaultdict, deque
import hmac
import json
import logging
import mimetypes
import os
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, NamedTuple, Optional
from urllib.parse import parse_qs, urlparse

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from simulation import api_schemas as schemas
from simulation.clip_store import ClipError, ClipStore
from simulation.simulator import TrafficSimulator
from simulation.bridge_contracts import (
    SCHEMA_VERSION,
    SIM_PAGE_ROLES,
    create_sim_login_code,
    get_or_create_bridge_token,
    is_valid_bridge_token,
)
from simulation.scenario_manager import SCENARIOS
from simulation.web_session import SimSessions

BRIDGE_TOKEN = get_or_create_bridge_token()
SESSIONS = SimSessions()
from traffic.vehicle import TurnIntent
from sumo.sumo_connector import SumoConnector

WEB_DIR = os.path.join(ROOT_DIR, "web")
DATA_DIR = os.path.abspath(os.getenv("URBANFLOW_SIM_DATA_DIR", "").strip() or os.path.join(ROOT_DIR, "data"))

SIM = TrafficSimulator(DATA_DIR)
SUMO = SumoConnector(os.path.join(DATA_DIR, "sumo"))
CLIPS = ClipStore(DATA_DIR)
LOGGER = logging.getLogger("urban_flow.simulator")

MAX_JSON_BYTES = 64 * 1024
MAX_CLIP_JSON_BYTES = 100 * 1024 * 1024
MAX_SINGLE_CLIP_BYTES = 30 * 1024 * 1024


class _RateLimiter:
    """Thread-safe sliding-window rate limiter per client IP and bucket."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def allow(self, client_ip: str, bucket: str, limit: int, window_sec: float) -> bool:
        now = time.monotonic()
        key = (client_ip, bucket)
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_sec:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True


RATE_LIMITER = _RateLimiter()


def _sim_loop() -> None:
    target_dt = 1.0 / 30.0
    last = time.perf_counter()
    while True:
        now = time.perf_counter()
        dt = now - last
        last = now
        SIM.step(dt)
        elapsed = time.perf_counter() - now
        sleep_t = target_dt - elapsed
        if sleep_t > 0:
            time.sleep(sleep_t)


# The page uses only its own files, and nothing from the internet (FM-1)
PAGE_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "media-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"
)
APPROVED_FRAME_ANCESTORS = (
    "'self' "
    "http://127.0.0.1:8000 http://localhost:8000 "
    "http://127.0.0.1:5174 http://localhost:5174 "
    "app://urbanflow"
)


# --- Access rules -----------------------------------------------------------
# Roles and their rights. Pages get a role through a signed one-time link; the Urban Flow backend uses the bridge token.
VIEW, CONTROL, FILES, BRIDGE = "view", "control", "files", "bridge"
ROLE_RIGHTS = {
    "viewer": frozenset({VIEW}),
    "operator": frozenset({VIEW, CONTROL, FILES}),
    "backend": frozenset({VIEW, CONTROL, BRIDGE}),
}
PUBLIC, SIGNED_IN = "public", "signed-in"
MAX_CLIP_BASE64 = MAX_SINGLE_CLIP_BYTES * 4 // 3 + 200


class Endpoint(NamedTuple):
    """One line per endpoint. What is not listed in ENDPOINTS does not exist, so nothing can be forgotten."""
    handler: str
    right: str
    schema: Callable = schemas.EMPTY
    max_bytes: int = MAX_JSON_BYTES
    heavy: bool = False


ENDPOINTS: dict[tuple[str, str], Endpoint] = {
    # read only
    ("GET", "/api/state"): Endpoint("_api_state", VIEW),
    ("GET", "/api/scenarios"): Endpoint("_api_scenarios", VIEW),
    ("GET", "/api/sumo_status"): Endpoint("_api_sumo_status", VIEW),
    # change the simulation
    ("POST", "/api/scenario"): Endpoint("_api_scenario", CONTROL, schemas.SCENARIO),
    ("POST", "/api/signal_mode"): Endpoint("_api_signal_mode", CONTROL, schemas.SIGNAL_MODE),
    ("POST", "/api/signal_manual"): Endpoint("_api_signal_manual", CONTROL, schemas.SIGNAL_MANUAL),
    ("POST", "/api/generator"): Endpoint("_api_generator", CONTROL, schemas.GENERATOR),
    ("POST", "/api/corridor"): Endpoint("_api_corridor", CONTROL, schemas.CORRIDOR),
    ("POST", "/api/select_junction"): Endpoint("_api_select_junction", CONTROL, schemas.SELECT_JUNCTION),
    ("POST", "/api/spawn_emergency"): Endpoint("_api_spawn_emergency", CONTROL, schemas.SPAWN_EMERGENCY),
    ("POST", "/api/sim_control"): Endpoint("_api_sim_control", CONTROL, schemas.SIM_CONTROL),
    # read or write files
    ("GET", "/api/clip_download"): Endpoint("_api_clip_download", FILES),
    ("POST", "/api/save_clips"): Endpoint("_api_save_clips", FILES, schemas.clips(MAX_CLIP_BASE64), MAX_CLIP_JSON_BYTES, True),
    ("POST", "/api/export"): Endpoint("_api_export", FILES, heavy=True),
    ("POST", "/api/sumo_generate"): Endpoint("_api_sumo_generate", FILES, heavy=True),
    # Urban Flow backend only
    ("GET", "/api/v1/bridge/health"): Endpoint("_bridge_health", BRIDGE),
    ("GET", "/api/v1/bridge/junctions"): Endpoint("_bridge_junctions", BRIDGE),
    ("GET", "/api/v1/bridge/metrics"): Endpoint("_bridge_metrics", BRIDGE),
    ("POST", "/api/v1/bridge/signal-decision"): Endpoint("_bridge_signal_decision", BRIDGE, schemas.BRIDGE_MESSAGE),
    ("POST", "/api/v1/bridge/platoon"): Endpoint("_bridge_platoon", BRIDGE, schemas.BRIDGE_MESSAGE),
    ("POST", "/api/v1/bridge/emergency"): Endpoint("_bridge_emergency", BRIDGE, schemas.BRIDGE_MESSAGE),
    ("POST", "/api/v1/bridge/control"): Endpoint("_bridge_control", BRIDGE, schemas.BRIDGE_MESSAGE),
    # sessions
    ("POST", "/api/session/login"): Endpoint("_session_login", PUBLIC, schemas.LOGIN, 1024),
    ("POST", "/api/session/logout"): Endpoint("_session_logout", SIGNED_IN),
}

ERROR_CODES = {
    400: "invalid_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed", 409: "conflict",
    413: "too_large", 422: "rejected", 429: "too_many_requests", 500: "internal_error", 503: "unavailable", 507: "storage_full",
}
STATIC_TYPES = {".html", ".js", ".css", ".png", ".jpg", ".svg", ".ico", ".json", ".woff2", ".glb", ".mp3"}
MAX_CONNECTIONS = 64
CLIP_UPLOADS = threading.Semaphore(1)  # one recording is up to 100 MB in memory


class ApiError(Exception):
    """An answer for the caller. The message must never contain paths, secrets or received values."""

    def __init__(self, status: int, message: str, code: str = "") -> None:
        super().__init__(message)
        self.status, self.message, self.code = status, message, code or ERROR_CODES.get(status, "error")


class GameHandler(BaseHTTPRequestHandler):
    server_version = "UrbanFlow"
    sys_version = ""
    timeout = 60  # a stalled connection cannot hold a thread for ever

    def log_message(self, format: str, *args) -> None:
        pass  # Keep console clean

    def _client_ip(self) -> str:
        return self.client_address[0] if self.client_address else "127.0.0.1"

    # -- answers ------------------------------------------------------------
    def _send_security_headers(self, allow_local_frame: bool = False) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        if allow_local_frame:
            self.send_header("Content-Security-Policy", f"{PAGE_POLICY}; frame-ancestors {APPROVED_FRAME_ANCESTORS}")
        else:
            self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200, extra: Optional[dict] = None, frame: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self._send_security_headers(allow_local_frame=frame)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, data: dict, status: int = 200) -> None:
        if status >= 400:  # every error has the same three fields
            data = {**data, "ok": False, "error": data.get("error") or ERROR_CODES.get(status, "error"), "msg": data.get("msg") or "The request was refused"}
        self._send_bytes(json.dumps(data).encode("utf-8"), "application/json", status)

    def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
        """Also used by the base class, for example for unknown methods: same format, no internals."""
        status = 405 if code == 501 else code
        self.close_connection = True
        self._send_json({"msg": {404: "Not found", 405: "Method not allowed"}.get(status, "Invalid request")}, status)

    # -- who is calling -----------------------------------------------------
    def _allowed_hosts(self) -> set[str]:
        port = self.server.server_address[1]
        extra = os.getenv("URBANFLOW_SIM_ALLOWED_HOSTS", "")
        return {f"127.0.0.1:{port}", f"localhost:{port}"} | {h.strip().lower() for h in extra.split(",") if h.strip()}

    def _check_host_and_origin(self) -> None:
        """Keeps foreign web pages out. This is never a proof of identity: any program can send these headers."""
        hosts = self._allowed_hosts()
        if (self.headers.get("Host") or "").strip().lower() not in hosts:
            raise ApiError(400, "Invalid Host header")
        origin = self.headers.get("Origin")
        if self.command != "GET" and origin and origin.strip().lower() not in {f"http://{h}" for h in hosts}:
            raise ApiError(403, "Cross-origin request forbidden")

    def _role(self) -> Optional[str]:
        """The role proven by a session or by the bridge token, or None."""
        role = SESSIONS.role(self.headers.get("X-UF-Sim-Session"))
        if role:
            return role
        provided = self.headers.get("X-UrbanFlow-Bridge-Token", "").strip()
        if not provided:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                provided = auth[7:].strip()
        if is_valid_bridge_token(provided) and is_valid_bridge_token(BRIDGE_TOKEN) and hmac.compare_digest(provided, BRIDGE_TOKEN):
            return "backend"
        return None

    def _authorize(self, endpoint: Optional[Endpoint]) -> str:
        """Returns the caller's name for rate limits. Raises before any endpoint code or body is touched."""
        if endpoint and endpoint.right == PUBLIC:
            return "public"
        if endpoint and endpoint.right == BRIDGE and not is_valid_bridge_token(BRIDGE_TOKEN):
            raise ApiError(503, "Bridge authentication unavailable")  # fail closed
        role = self._role()
        if role is None:
            self._limit("auth-failed", 30, 5.0)  # only failures count, so nobody can lock out a signed-in user (UF-09)
            LOGGER.warning("Refused %s request without valid credentials", self.command)
            raise ApiError(401, "Please sign in")  # the same answer for unknown addresses, so strangers cannot explore
        self._known_caller = True
        if endpoint is None:
            raise ApiError(404, "Not found")
        if endpoint.right != SIGNED_IN and endpoint.right not in ROLE_RIGHTS[role]:
            raise ApiError(403, "Your role does not allow this")
        return role

    def _limit(self, bucket: str, count: int, window: float) -> None:
        if not RATE_LIMITER.allow(self._client_ip(), bucket, count, window):
            raise ApiError(429, "Too many requests")

    # -- requests -----------------------------------------------------------
    def _content_length(self) -> int:
        raw = self.headers.get("Content-Length", "0").strip()
        if self.headers.get("Transfer-Encoding") or not raw.isascii() or not raw.isdigit() or len(raw) > 12:
            raise ApiError(400, "Invalid Content-Length")
        return int(raw)

    def _read_json(self, max_bytes: int) -> dict:
        length = self._content_length()
        if length > max_bytes:
            raise ApiError(413, "Payload too large")
        self._body_taken = True
        if length == 0:
            return {}

        def no_constants(_name: str) -> None:
            raise ValueError("NaN and Infinity are not valid JSON")

        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"), parse_constant=no_constants, parse_int=schemas.json_int)
        except (ValueError, RecursionError):
            raise ApiError(400, "Invalid JSON payload") from None
        if not isinstance(data, dict):
            raise ApiError(400, "JSON body must be an object")
        return data

    def _dispatch(self) -> None:
        self._body_taken = self._known_caller = False
        try:
            self._check_host_and_origin()
            parsed = urlparse(self.path)
            if self.command == "GET" and not parsed.path.lower().startswith("/api"):
                self._limit("page", 120, 1.0)
                self._serve_page(parsed.path)
                return
            endpoint = ENDPOINTS.get((self.command, parsed.path))
            role = self._authorize(endpoint)
            if self.command == "GET":
                self._limit(f"get:{role}", 120, 1.0)
                self._query = parsed.query
                getattr(self, endpoint.handler)({})
                return
            if endpoint.heavy:
                self._limit(f"heavy:{role}", 4, 10.0)
            elif role != "public":
                self._limit(f"post:{role}", 30, 5.0)
            if endpoint.max_bytes > MAX_JSON_BYTES and not CLIP_UPLOADS.acquire(blocking=False):
                raise ApiError(503, "Another recording is being saved. Try again in a moment.")
            try:
                body = endpoint.schema(self._read_json(endpoint.max_bytes), "Request")
                getattr(self, endpoint.handler)(body)
            finally:
                if endpoint.max_bytes > MAX_JSON_BYTES:
                    CLIP_UPLOADS.release()
        except schemas.SchemaError as exc:
            self._refuse(ApiError(400, str(exc)))
        except (ApiError, ClipError) as exc:
            self._refuse(exc)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            LOGGER.exception("Unexpected error in the simulator API")
            self._refuse(ApiError(500, "Internal error"))

    def _refuse(self, error) -> None:
        # Take in what the client is still sending, otherwise Windows can cut the connection before the client
        # sees the reason. Strangers get this only for small requests; nothing is kept in memory.
        try:
            left = 0 if self._body_taken else self._content_length()
            left = min(left, 2 * MAX_CLIP_JSON_BYTES if self._known_caller else MAX_JSON_BYTES)
            self.connection.settimeout(0.5)
            deadline = time.monotonic() + 15
            while left > 0 and time.monotonic() < deadline:
                chunk = self.rfile.read1(min(left, 1024 * 1024))
                if not chunk:
                    break
                left -= len(chunk)
        except (ApiError, OSError, ValueError):
            pass
        finally:
            self.connection.settimeout(self.timeout)
        self.close_connection = True
        try:
            self._send_json({"error": error.code, "msg": error.message}, error.status)
        except OSError:
            pass

    do_GET = _dispatch
    do_POST = _dispatch

    # -- page files -----------------------------------------------------------
    def _serve_page(self, path: str) -> None:
        relative = "index.html" if path == "/" else path.lstrip("/")
        root = os.path.realpath(WEB_DIR)
        full_path = os.path.realpath(os.path.join(root, relative)) if "\0" not in relative and ":" not in relative else ""
        extension = os.path.splitext(full_path)[1].lower()
        if not full_path.startswith(root + os.sep) or extension not in STATIC_TYPES or not os.path.isfile(full_path):
            raise ApiError(404, "Not found")
        with open(full_path, "rb") as f:
            data = f.read()
        self._send_bytes(data, mimetypes.guess_type(full_path)[0] or "application/octet-stream", frame=extension == ".html")

    # -- sessions -------------------------------------------------------------
    def _session_login(self, body: dict) -> None:
        session = SESSIONS.login(body["code"], BRIDGE_TOKEN)
        if session is None:
            self._limit("login-failed", 20, 60.0)  # genuine codes are never held up by somebody else's attempts
            raise ApiError(401, "This sign-in link has expired or was already used")
        self._send_json({"ok": True, "session": session, "role": SESSIONS.role(session)})

    def _session_logout(self, body: dict) -> None:
        SESSIONS.logout(self.headers.get("X-UF-Sim-Session"))
        self._send_json({"ok": True})

    # -- read only --------------------------------------------------------------
    def _api_state(self, body: dict) -> None:
        raw = SIM.cached_state_json
        if len(raw) > 2:
            self._send_bytes(raw, "application/json")
        else:
            self._send_json(SIM.get_state())

    def _api_scenarios(self, body: dict) -> None:
        self._send_json({"scenarios": SCENARIOS})

    def _api_sumo_status(self, body: dict) -> None:
        self._send_json({"available": SUMO.is_available(), "connected": SUMO.connected})

    # -- change the simulation ----------------------------------------------------
    def _api_scenario(self, body: dict) -> None:
        self._send_json(SIM.load_scenario(body.get("scenario", "normal_city"), body.get("custom")))

    def _api_signal_mode(self, body: dict) -> None:
        with SIM.lock:
            if "mode" in body:
                SIM.signal_mode = body["mode"]
                for sig in SIM.intersections.values():
                    sig.manual_override = False
                SIM.log_event(f"Signal mode switched to {body['mode'].upper()}")
            if "fixed" in body:
                SIM.fixed_ctrl.configure(**body["fixed"])
            if "coordinated" in body:
                SIM.coord_ctrl.configure(**body["coordinated"])
            mode = SIM.signal_mode
        self._send_json({"ok": True, "mode": mode})

    def _api_signal_manual(self, body: dict) -> None:
        iid = body.get("int_id", "INT_B")
        action = body.get("action")
        with SIM.lock:
            sig = SIM.intersections.get(iid)
            if not sig:
                raise ApiError(400, "Invalid intersection")
            if action == "RESUME_AUTO":
                sig.manual_override = False
                SIM.log_event(f"{iid} returned to automatic {SIM.signal_mode.upper()} control")
                result = {"ok": True, "msg": "Resumed automatic control"}
            elif action:
                change, event, answer = {
                    "NS_GREEN": (sig.set_ns_green, "NORTH-SOUTH GREEN", "N-S Green"),
                    "EW_GREEN": (sig.set_ew_green, "EAST-WEST GREEN", "E-W Green"),
                    "NS_LEFT": (sig.set_ns_left_green, "N-S LEFT GREEN", "N-S Left Green"),
                    "EW_LEFT": (sig.set_ew_left_green, "E-W LEFT GREEN", "E-W Left Green"),
                    "ALL_RED": (sig.set_all_red, "ALL RED", "All Red"),
                }[action]
                sig.manual_override = True
                change()
                if action == "ALL_RED":
                    sig.phase_label = "ALL RED (MANUAL)"
                SIM.log_event(f"Manual override: {iid} {event}")
                result = {"ok": True, "msg": f"{iid} {answer}"}
            else:
                ok, msg = sig.try_set_movement(body["movement"], body.get("color", "RED"))
                if ok:
                    SIM.log_event(f"Manual: {iid} {msg}")
                result = {"ok": ok, "msg": msg}
        self._send_json(result)

    def _api_generator(self, body: dict) -> None:
        with SIM.lock:
            generator = SIM.vehicle_mgr.generator
            if "preset" in body:
                generator.apply_preset(body["preset"])
                SIM.log_event(f"Traffic preset: {body['preset'].upper()}")
            if "rates" in body:
                generator.set_rates(body["rates"])
            if "junction_rates" in body:
                generator.set_all_junction_rates(body["junction_rates"])
            if "enabled" in body:
                generator.enabled = body["enabled"]
                SIM.log_event("Traffic spawning " + ("STARTED" if generator.enabled else "PAUSED"))
            result = {"ok": True, "generator": generator.to_dict()}
            encoded = json.dumps(result).encode("utf-8")
        self._send_bytes(encoded, "application/json")

    def _api_corridor(self, body: dict) -> None:
        metadata = {
            k: body[k]
            for k in ("corridor_name", "scale_meters_per_unit", "junction_mapping", "road_mapping", "approach_mapping")
            if k in body
        }
        result = SIM.configure_corridor(
            num_junctions=body.get("num_junctions", 4),
            spacing=float(body.get("spacing", 120.0)),
            custom_positions=body.get("custom_positions"),
            metadata=metadata or None,
            safe_guard=not body.get("force", False),
        )
        self._send_json(result, 409 if result.get("conflict") else 200)

    def _api_select_junction(self, body: dict) -> None:
        result = SIM.select_junction(body["int_id"])
        self._send_json(result, 200 if result.get("ok") else 400)

    def _api_spawn_emergency(self, body: dict) -> None:
        approach, subtype = body.get("approach", "SOUTH"), body.get("subtype", "Ambulance")
        with SIM.lock:
            vehicle = SIM.vehicle_mgr.spawn_vehicle(
                approach, subtype, TurnIntent(body.get("turn", "STRAIGHT")), SIM.sim_time, "INT_B", force=True
            )
            if vehicle:
                SIM.log_event(f"Dispatched {subtype} ({vehicle.id}) from {approach}")
        self._send_json({"ok": True, "id": vehicle.id} if vehicle else {"ok": False, "msg": "Could not spawn"})

    def _api_sim_control(self, body: dict) -> None:
        with SIM.lock:
            if "paused" in body:
                SIM.paused = body["paused"]
            if "speed_mult" in body:
                SIM.speed_mult = max(0.25, min(10.0, float(body["speed_mult"])))
            if body.get("restart"):
                SIM.load_scenario(SIM.scenario)
            if "weather" in body:
                SIM.weather = body["weather"]
            if "time_of_day" in body:
                SIM.time_of_day = float(body["time_of_day"])
            replay = body.get("replay")
            if replay == "start":
                SIM.replay_mode, SIM.replay_idx, SIM.paused = True, 0, False
            elif replay == "stop":
                SIM.replay_mode = False
            elif replay == "seek":
                SIM.replay_idx = body.get("idx", 0)
        self._send_json({"ok": True})

    # -- files ------------------------------------------------------------------
    def _api_export(self, body: dict) -> None:
        with SIM.lock:
            result = SIM.metrics.export_results(SIM.scenario, SIM.signal_mode, SIM.last_summary)
            SIM.log_event("Exported results.csv & results.json")
        self._send_json({"ok": True, "files": ["results.csv", "results.json"], "summary": result["summary"]})

    def _api_sumo_generate(self, body: dict) -> None:
        config = SUMO.generate_corridor_config()
        self._send_json({"ok": True, "config_name": os.path.basename(config), "available": SUMO.is_available()})

    def _api_save_clips(self, body: dict) -> None:
        videos: dict[str, bytes] = {}
        for side in schemas.SIDES:
            encoded = body.pop(side, None)
            if not encoded:
                continue
            if encoded.startswith("data:") and "," in encoded[:200]:
                encoded = encoded.split(",", 1)[1]
            if not encoded:
                continue  # the browser recorded nothing for this side; keep the others
            try:
                videos[side] = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                raise ApiError(400, f"Invalid base64 for {side}") from None
            if len(videos[side]) > MAX_SINGLE_CLIP_BYTES:
                raise ApiError(413, f"Clip {side} exceeds the size limit")
        name, files, ready = CLIPS.save(videos, body.get("format", "webm"), body.get("telemetry", []))
        SIM.log_event(f"Saved CCTV clips {name}")
        urls = {side: f"/api/clip_download?clip={name}&file={side}.mp4" for side in ready}
        self._send_json({"ok": True, "clip_name": name, "files": files, "urls": urls})

    def _api_clip_download(self, body: dict) -> None:
        query = parse_qs(self._query, max_num_fields=4)
        name = (query.get("file") or [""])[0]
        path = CLIPS.open_file((query.get("clip") or [""])[0], name)
        if path is None:
            raise ApiError(404, "Clip not found")
        self._send_bytes(path.read_bytes(), "video/mp4", extra={"Content-Disposition": f'attachment; filename="{name}"'})

    # -- Urban Flow backend -------------------------------------------------------
    def _bridge_health(self, body: dict) -> None:
        with SIM.lock:
            result = {
                "ok": True,
                "schema_version": SCHEMA_VERSION,
                "sim_time": round(SIM.sim_time, 2),
                "paused": SIM.paused,
                "signal_mode": SIM.signal_mode,
                "num_junctions": len(SIM.intersections),
            }
        self._send_json(result)

    def _bridge_junctions(self, body: dict) -> None:
        self._send_json({"ok": True, "schema_version": SCHEMA_VERSION, "junctions": SIM.get_junction_states_v1()})

    def _bridge_metrics(self, body: dict) -> None:
        with SIM.lock:
            metrics = SIM.last_summary
        self._send_json({"ok": True, "schema_version": SCHEMA_VERSION, "metrics": metrics})

    def _bridge_signal_decision(self, body: dict) -> None:
        code, result = SIM.apply_safe_signal_decision(body)
        self._send_json(result, code)

    def _bridge_platoon(self, body: dict) -> None:
        code, result = SIM.receive_platoon_event(body)
        self._send_json(result, code)

    def _bridge_emergency(self, body: dict) -> None:
        code, result = SIM.receive_emergency_event(body)
        self._send_json(result, code)

    def _bridge_control(self, body: dict) -> None:
        code, result = SIM.control_lifecycle(body.get("action", ""))
        self._send_json(result, code)


class GameServer(ThreadingHTTPServer):
    """One thread for each connection, but only so many (UF-13). A browser tab uses up to 6 connections."""

    daemon_threads = True

    def __init__(self, *args, **kwargs) -> None:
        self._places = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address) -> None:
        if not self._places.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._places.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._places.release()


def main() -> None:
    parser = argparse.ArgumentParser(description="TRAFFIC COMMAND: Urban Flow")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--link", action="store_true", help="print a one-time sign-in address for the running simulator")
    parser.add_argument("--role", choices=SIM_PAGE_ROLES, default="operator", help="with --link: viewer can only watch")
    args = parser.parse_args()
    if args.link:
        print(f"http://127.0.0.1:{args.port}/#login={create_sim_login_code(BRIDGE_TOKEN, args.role)}")
        return

    t = threading.Thread(target=_sim_loop, daemon=True)
    t.start()

    server = GameServer(("127.0.0.1", args.port), GameHandler)
    url = f"http://127.0.0.1:{args.port}"
    print(f"TRAFFIC COMMAND: Urban Flow running at {url}")
    if not args.no_browser:
        webbrowser.open(f"{url}/#login={create_sim_login_code(BRIDGE_TOKEN)}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.shutdown()


if __name__ == "__main__":
    main()
