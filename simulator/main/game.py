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
import datetime
import hmac
import json
import math
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from simulation.simulator import TrafficSimulator
from simulation.bridge_contracts import (
    SCHEMA_VERSION,
    get_or_create_bridge_token,
    is_valid_bridge_token,
)
from simulation.scenario_manager import SCENARIOS

BRIDGE_TOKEN = get_or_create_bridge_token()
from traffic.vehicle import TurnIntent
from sumo.sumo_connector import SumoConnector

WEB_DIR = os.path.join(ROOT_DIR, "web")
DATA_DIR = os.path.join(ROOT_DIR, "data")

SIM = TrafficSimulator(DATA_DIR)
SUMO = SumoConnector(os.path.join(DATA_DIR, "sumo"))

MAX_JSON_BYTES = 64 * 1024
MAX_CLIP_JSON_BYTES = 100 * 1024 * 1024
MAX_SINGLE_CLIP_BYTES = 30 * 1024 * 1024
ALLOWED_APPROACHES = {"NORTH", "SOUTH", "EAST", "WEST"}
ALLOWED_EMERGENCY_SUBTYPES = {"Ambulance", "Fire Truck", "Police"}
ALLOWED_TURNS = {"STRAIGHT", "LEFT", "RIGHT"}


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


APPROVED_FRAME_ANCESTORS = (
    "'self' "
    "http://127.0.0.1:8000 http://localhost:8000 "
    "http://127.0.0.1:5174 http://localhost:5174 "
    "app://urbanflow"
)


class GameHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        pass  # Keep console clean

    def _client_ip(self) -> str:
        return self.client_address[0] if self.client_address else "127.0.0.1"

    def _send_security_headers(self, allow_local_frame: bool = False) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        if allow_local_frame:
            self.send_header("Content-Security-Policy", f"frame-ancestors {APPROVED_FRAME_ANCESTORS}")
        else:
            self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")

    def _send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _check_rate_limit(self, bucket: str, limit: int, window_sec: float) -> bool:
        if not RATE_LIMITER.allow(self._client_ip(), bucket, limit, window_sec):
            self._send_json({"ok": False, "msg": "Rate limit exceeded"}, 429)
            return False
        return True

    def _is_same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if origin:
            host = urlparse(origin).hostname
            return host in ("127.0.0.1", "localhost")
        referer = self.headers.get("Referer")
        if referer:
            host = urlparse(referer).hostname
            return host in ("127.0.0.1", "localhost")
        return True

    def _verify_bridge_auth(self) -> bool:
        if self._client_ip() not in ("127.0.0.1", "::1"):
            self._send_json({"ok": False, "msg": "Localhost-only bridge access"}, 403)
            return False
        if not self._is_same_origin():
            self._send_json({"ok": False, "msg": "Cross-origin bridge request forbidden"}, 403)
            return False
        expected = BRIDGE_TOKEN
        if not is_valid_bridge_token(expected):
            # Fail closed if server token is missing or corrupted
            self._send_json({"ok": False, "msg": "Bridge authentication unavailable (fail-closed)"}, 503)
            return False
        provided = self.headers.get("X-UrbanFlow-Bridge-Token", "").strip()
        if not provided:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                provided = auth[7:].strip()
        if not is_valid_bridge_token(provided) or not hmac.compare_digest(provided, expected):
            self._send_json({"ok": False, "msg": "Unauthorized: valid bridge token required"}, 401)
            return False
        return True

    def _read_json(self, max_bytes: int = MAX_JSON_BYTES) -> tuple[dict | None, int, str]:
        try:
            length = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            return None, 400, "Invalid Content-Length"
        if length < 0:
            return None, 400, "Invalid Content-Length"
        if length > max_bytes:
            return None, 413, "Payload too large"
        if length == 0:
            return {}, 200, ""
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, 400, "Invalid JSON payload"
        if not isinstance(data, dict):
            return None, 400, "JSON body must be an object"
        return data, 200, ""

    def do_GET(self) -> None:
        if not self._check_rate_limit("get", 120, 1.0):
            return
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/state":
            raw = SIM.cached_state_json
            if len(raw) > 2:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self._send_security_headers()
                self.end_headers()
                self.wfile.write(raw)
                return
            self._send_json(SIM.get_state())
            return
        if path == "/api/scenarios":
            self._send_json({"scenarios": SCENARIOS})
            return
        if path == "/api/sumo_status":
            self._send_json({
                "available": SUMO.is_available(),
                "sumo_bin": SUMO.sumo_bin,
                "connected": SUMO.connected,
            })
            return

        if path == "/api/v1/bridge/health":
            if not self._verify_bridge_auth():
                return
            with SIM.lock:
                self._send_json({
                    "ok": True,
                    "schema_version": SCHEMA_VERSION,
                    "sim_time": round(SIM.sim_time, 2),
                    "paused": SIM.paused,
                    "signal_mode": SIM.signal_mode,
                    "num_junctions": len(SIM.intersections),
                })
            return

        if path == "/api/v1/bridge/junctions":
            if not self._verify_bridge_auth():
                return
            self._send_json({
                "ok": True,
                "schema_version": SCHEMA_VERSION,
                "junctions": SIM.get_junction_states_v1(),
            })
            return

        if path == "/api/v1/bridge/metrics":
            if not self._verify_bridge_auth():
                return
            with SIM.lock:
                self._send_json({
                    "ok": True,
                    "schema_version": SCHEMA_VERSION,
                    "metrics": SIM.last_summary,
                })
            return

        if path == "/api/clip_download":
            qs = parse_qs(parsed.query)
            clip_name = (qs.get("clip") or [""])[0]
            fname = (qs.get("file") or [""])[0]
            if not re.fullmatch(r"clip_\d{8}_\d{6}", clip_name) or fname not in {"north.mp4", "south.mp4", "east.mp4", "west.mp4"}:
                self.send_error(400, "Invalid clip request")
                return
            clips_root = os.path.normpath(os.path.join(DATA_DIR, "clips"))
            fpath = os.path.normpath(os.path.join(clips_root, clip_name, fname))
            if os.path.commonpath([clips_root, fpath]) != clips_root or not os.path.isfile(fpath):
                self.send_error(404, "Clip not found")
                return
            with open(fpath, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(data)
            return

        # Static file serving
        if path == "/":
            path = "/index.html"
        rel = path.lstrip("/").replace("/", os.sep)
        full_path = os.path.normpath(os.path.join(WEB_DIR, rel))
        if os.path.commonpath([WEB_DIR, full_path]) != WEB_DIR or not os.path.isfile(full_path):
            self.send_error(404, "Not Found")
            return

        ctype, _ = mimetypes.guess_type(full_path)
        with open(full_path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers(allow_local_frame=full_path.endswith(".html"))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        if not self._is_same_origin():
            self._send_json({"ok": False, "msg": "Cross-origin POST forbidden"}, 403)
            return

        parsed = urlparse(self.path)
        path = parsed.path
        is_heavy = path in ("/api/save_clips", "/api/export", "/api/sumo_generate")
        if is_heavy:
            if not self._check_rate_limit("post_heavy", 4, 10.0):
                return
        elif not self._check_rate_limit("post", 30, 5.0):
            return

        max_len = MAX_CLIP_JSON_BYTES if path == "/api/save_clips" else MAX_JSON_BYTES
        body, err_status, err_msg = self._read_json(max_bytes=max_len)
        if body is None:
            self._send_json({"ok": False, "msg": err_msg}, err_status)
            return

        if path == "/api/scenario":
            sc_id = str(body.get("scenario", "normal_city"))
            custom = body.get("custom")
            if custom is not None:
                if not isinstance(custom, dict):
                    self._send_json({"ok": False, "msg": "Invalid custom scenario config"}, 400)
                    return
                emg = custom.get("emergency")
                if emg is not None:
                    if (
                        not isinstance(emg, dict)
                        or emg.get("subtype", "Ambulance") not in ALLOWED_EMERGENCY_SUBTYPES
                        or str(emg.get("direction", "SOUTH")).upper() not in ALLOWED_APPROACHES
                    ):
                        self._send_json({"ok": False, "msg": "Invalid custom emergency config"}, 400)
                        return
                    try:
                        int(emg.get("count", 1))
                    except (TypeError, ValueError):
                        self._send_json({"ok": False, "msg": "Invalid emergency count"}, 400)
                        return
            res = SIM.load_scenario(sc_id, custom)
            self._send_json(res)
            return

        if path == "/api/signal_mode":
            with SIM.lock:
                mode = body.get("mode", SIM.signal_mode)
                if mode in ("fixed", "coordinated"):
                    SIM.signal_mode = mode
                    for sig in SIM.intersections.values():
                        sig.manual_override = False
                    SIM.log_event(f"Signal mode switched to {mode.upper()}")
                if isinstance(body.get("fixed"), dict):
                    allowed_fixed = {
                        k: v for k, v in body["fixed"].items()
                        if k in ("ns_green", "ew_green", "yellow", "use_left_phase")
                    }
                    try:
                        SIM.fixed_ctrl.configure(**allowed_fixed)
                    except (TypeError, ValueError):
                        self._send_json({"ok": False, "msg": "Invalid fixed signal config"}, 400)
                        return
                if isinstance(body.get("coordinated"), dict):
                    allowed_coord = {
                        k: v for k, v in body["coordinated"].items()
                        if k in ("offset", "cycle_length", "green_duration", "yellow_duration", "phase_sequence")
                    }
                    try:
                        SIM.coord_ctrl.configure(**allowed_coord)
                    except (TypeError, ValueError):
                        self._send_json({"ok": False, "msg": "Invalid coordinated signal config"}, 400)
                        return
            self._send_json({"ok": True, "mode": SIM.signal_mode})
            return

        if path == "/api/signal_manual":
            with SIM.lock:
                iid = body.get("int_id", "INT_B")
                sig = SIM.intersections.get(iid)
                if not sig:
                    self._send_json({"ok": False, "msg": "Invalid intersection"}, 400)
                    return
                action = body.get("action")
                if action == "RESUME_AUTO":
                    sig.manual_override = False
                    SIM.log_event(f"{iid} returned to automatic {SIM.signal_mode.upper()} control")
                    self._send_json({"ok": True, "msg": "Resumed automatic control"})
                    return
                if action == "NS_GREEN":
                    sig.manual_override = True
                    sig.set_ns_green()
                    SIM.log_event(f"Manual override: {iid} NORTH-SOUTH GREEN")
                    self._send_json({"ok": True, "msg": f"{iid} N-S Green"})
                    return
                if action == "EW_GREEN":
                    sig.manual_override = True
                    sig.set_ew_green()
                    SIM.log_event(f"Manual override: {iid} EAST-WEST GREEN")
                    self._send_json({"ok": True, "msg": f"{iid} E-W Green"})
                    return
                if action == "NS_LEFT":
                    sig.manual_override = True
                    sig.set_ns_left_green()
                    SIM.log_event(f"Manual override: {iid} N-S LEFT GREEN")
                    self._send_json({"ok": True, "msg": f"{iid} N-S Left Green"})
                    return
                if action == "EW_LEFT":
                    sig.manual_override = True
                    sig.set_ew_left_green()
                    SIM.log_event(f"Manual override: {iid} E-W LEFT GREEN")
                    self._send_json({"ok": True, "msg": f"{iid} E-W Left Green"})
                    return
                if action == "ALL_RED":
                    sig.manual_override = True
                    sig.set_all_red()
                    sig.phase_label = "ALL RED (MANUAL)"
                    SIM.log_event(f"Manual override: {iid} ALL RED")
                    self._send_json({"ok": True, "msg": f"{iid} All Red"})
                    return

                mov = body.get("movement", "")
                col = body.get("color", "RED")
                ok, msg = sig.try_set_movement(mov, col)
                if ok:
                    SIM.log_event(f"Manual: {iid} {msg}")
                self._send_json({"ok": ok, "msg": msg})
            return

        if path == "/api/generator":
            with SIM.lock:
                if "preset" in body:
                    SIM.vehicle_mgr.generator.apply_preset(body["preset"])
                    SIM.log_event(f"Traffic preset: {body['preset'].upper()}")
                if "rates" in body:
                    SIM.vehicle_mgr.generator.set_rates(body["rates"])
                if "junction_rates" in body and isinstance(body["junction_rates"], dict):
                    SIM.vehicle_mgr.generator.set_all_junction_rates(body["junction_rates"])
                if "enabled" in body:
                    SIM.vehicle_mgr.generator.enabled = bool(body["enabled"])
                    SIM.log_event("Traffic spawning " + ("STARTED" if SIM.vehicle_mgr.generator.enabled else "PAUSED"))
            self._send_json({"ok": True, "generator": SIM.vehicle_mgr.generator.to_dict()})
            return

        if path == "/api/corridor":
            try:
                num_j = int(body.get("num_junctions", 4))
                spacing = float(body.get("spacing", 120.0))
            except (TypeError, ValueError):
                self._send_json({"ok": False, "msg": "Invalid corridor parameters"}, 400)
                return
            if num_j not in (3, 4) or not math.isfinite(spacing) or spacing < 80.0 or spacing > 220.0:
                self._send_json({"ok": False, "msg": "num_junctions must be 3 or 4, spacing 80-220m"}, 400)
                return

            custom_positions = None
            raw_pos = body.get("custom_positions")
            if isinstance(raw_pos, dict):
                custom_positions = {}
                for k, v in raw_pos.items():
                    if k not in ("INT_A", "INT_B", "INT_C", "INT_D") or not isinstance(v, (list, tuple)) or len(v) != 2:
                        self._send_json({"ok": False, "msg": "Invalid custom_positions entry"}, 400)
                        return
                    try:
                        px, pz = float(v[0]), float(v[1])
                    except (TypeError, ValueError):
                        self._send_json({"ok": False, "msg": "Invalid custom_positions coordinates"}, 400)
                        return
                    if not (math.isfinite(px) and math.isfinite(pz)) or abs(px) > 500.0 or abs(pz) > 1000.0:
                        self._send_json({"ok": False, "msg": "custom_positions out of bounds"}, 400)
                        return
                    custom_positions[k] = (px, pz)

            metadata = {
                k: body[k]
                for k in ("corridor_name", "scale_meters_per_unit", "junction_mapping", "road_mapping", "approach_mapping")
                if k in body
            }
            safe_guard = not bool(body.get("force", False))
            res = SIM.configure_corridor(
                num_junctions=num_j,
                spacing=spacing,
                custom_positions=custom_positions,
                metadata=metadata or None,
                safe_guard=safe_guard,
            )
            status = 409 if res.get("conflict") else 200
            self._send_json(res, status)
            return

        if path == "/api/select_junction":
            iid = str(body.get("int_id", "")).strip()
            res = SIM.select_junction(iid)
            self._send_json(res, 200 if res.get("ok") else 400)
            return

        if path == "/api/v1/bridge/signal-decision":
            if not self._verify_bridge_auth():
                return
            code, res = SIM.apply_safe_signal_decision(body)
            self._send_json(res, code)
            return

        if path == "/api/v1/bridge/platoon":
            if not self._verify_bridge_auth():
                return
            code, res = SIM.receive_platoon_event(body)
            self._send_json(res, code)
            return

        if path == "/api/v1/bridge/emergency":
            if not self._verify_bridge_auth():
                return
            code, res = SIM.receive_emergency_event(body)
            self._send_json(res, code)
            return

        if path == "/api/v1/bridge/control":
            if not self._verify_bridge_auth():
                return
            code, res = SIM.control_lifecycle(body.get("action", ""))
            self._send_json(res, code)
            return

        if path == "/api/spawn_emergency":
            approach = str(body.get("approach", "SOUTH")).upper()
            subtype = str(body.get("subtype", "Ambulance"))
            turn_str = str(body.get("turn", "STRAIGHT")).upper()
            if approach not in ALLOWED_APPROACHES or subtype not in ALLOWED_EMERGENCY_SUBTYPES or turn_str not in ALLOWED_TURNS:
                self._send_json({"ok": False, "msg": "Invalid emergency spawn parameters"}, 400)
                return
            with SIM.lock:
                turn = TurnIntent(turn_str)
                v = SIM.vehicle_mgr.spawn_vehicle(approach, subtype, turn, SIM.sim_time, "INT_B", force=True)
                if v:
                    SIM.log_event(f"Dispatched {subtype} ({v.id}) from {approach}")
                    self._send_json({"ok": True, "id": v.id})
                else:
                    self._send_json({"ok": False, "msg": "Could not spawn"})
            return

        if path == "/api/sim_control":
            with SIM.lock:
                if "paused" in body:
                    SIM.paused = bool(body["paused"])
                if "speed_mult" in body:
                    try:
                        spd = float(body["speed_mult"])
                    except (TypeError, ValueError):
                        self._send_json({"ok": False, "msg": "Invalid speed_mult"}, 400)
                        return
                    if not math.isfinite(spd):
                        self._send_json({"ok": False, "msg": "Invalid speed_mult"}, 400)
                        return
                    SIM.speed_mult = max(0.25, min(10.0, spd))
                if body.get("restart"):
                    SIM.load_scenario(SIM.scenario)
                if "weather" in body and body["weather"] in ("clear", "rain"):
                    SIM.weather = body["weather"]
                if "time_of_day" in body:
                    try:
                        tod = float(body["time_of_day"])
                    except (TypeError, ValueError):
                        self._send_json({"ok": False, "msg": "Invalid time_of_day"}, 400)
                        return
                    if math.isfinite(tod):
                        SIM.time_of_day = max(0.0, min(24.0, tod))
                if body.get("replay") == "start":
                    SIM.replay_mode = True
                    SIM.replay_idx = 0
                    SIM.paused = False
                elif body.get("replay") == "stop":
                    SIM.replay_mode = False
                elif body.get("replay") == "seek":
                    try:
                        SIM.replay_idx = max(0, int(body.get("idx", 0)))
                    except (TypeError, ValueError):
                        self._send_json({"ok": False, "msg": "Invalid replay idx"}, 400)
                        return
            self._send_json({"ok": True})
            return

        if path == "/api/export":
            with SIM.lock:
                res = SIM.metrics.export_results(SIM.scenario, SIM.signal_mode, SIM.last_summary)
                SIM.log_event("Exported results.csv & results.json")
            self._send_json({"ok": True, **res})
            return

        if path == "/api/sumo_generate":
            cfg = SUMO.generate_corridor_config()
            self._send_json({"ok": True, "config_path": cfg, "available": SUMO.is_available()})
            return

        if path == "/api/save_clips":
            src_fmt = "mp4" if body.get("format") == "mp4" else "webm"
            decoded_clips: dict[str, bytes] = {}
            for side in ("north", "south", "east", "west"):
                b64 = body.get(side)
                if b64:
                    if not isinstance(b64, str):
                        self._send_json({"ok": False, "msg": f"Invalid clip payload for {side}"}, 400)
                        return
                    if "," in b64:
                        b64 = b64.split(",", 1)[1]
                    try:
                        raw_bytes = base64.b64decode(b64, validate=True)
                    except (binascii.Error, ValueError):
                        self._send_json({"ok": False, "msg": f"Invalid base64 for {side}"}, 400)
                        return
                    if len(raw_bytes) > MAX_SINGLE_CLIP_BYTES:
                        self._send_json({"ok": False, "msg": f"Clip {side} exceeds size limit"}, 413)
                        return
                    decoded_clips[side] = raw_bytes

            telemetry = body.get("telemetry", [])
            if not isinstance(telemetry, list) or len(telemetry) > 5000:
                self._send_json({"ok": False, "msg": "Invalid telemetry payload"}, 400)
                return

            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            clip_name = f"clip_{ts}"
            out_dir = os.path.join(DATA_DIR, "clips", clip_name)
            os.makedirs(out_dir, exist_ok=True)
            ffmpeg_bin = shutil.which("ffmpeg")
            saved = []
            urls = {}
            for side, raw_bytes in decoded_clips.items():
                mp4_path = os.path.join(out_dir, f"{side}.mp4")
                if src_fmt == "mp4":
                    with open(mp4_path, "wb") as f:
                        f.write(raw_bytes)
                    saved.append(mp4_path)
                    urls[side] = f"/api/clip_download?clip={clip_name}&file={side}.mp4"
                else:
                    webm_path = os.path.join(out_dir, f"{side}.webm")
                    with open(webm_path, "wb") as f:
                        f.write(raw_bytes)
                    if ffmpeg_bin:
                        conv = subprocess.run(
                            [
                                ffmpeg_bin, "-y", "-i", webm_path,
                                "-c:v", "libx264", "-crf", "14", "-preset", "medium",
                                "-profile:v", "high", "-level:v", "4.1",
                                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                                mp4_path,
                            ],
                            capture_output=True,
                            check=False,
                        )
                        if conv.returncode == 0 and os.path.isfile(mp4_path):
                            os.remove(webm_path)
                            saved.append(mp4_path)
                            urls[side] = f"/api/clip_download?clip={clip_name}&file={side}.mp4"
                            continue
                    saved.append(webm_path)
            tele_path = os.path.join(out_dir, "telemetry.json")
            with open(tele_path, "w", encoding="utf-8") as f:
                json.dump(telemetry, f, indent=2)
            saved.append(tele_path)
            SIM.log_event(f"Saved 4-side MP4 CCTV clips to {out_dir}")
            self._send_json({"ok": True, "folder": out_dir, "clip_name": clip_name, "files": saved, "urls": urls})
            return

        self.send_error(404, "Unknown endpoint")


def main() -> None:
    parser = argparse.ArgumentParser(description="TRAFFIC COMMAND: Urban Flow")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    t = threading.Thread(target=_sim_loop, daemon=True)
    t.start()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), GameHandler)
    url = f"http://127.0.0.1:{args.port}"
    print(f"TRAFFIC COMMAND: Urban Flow running at {url}")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.shutdown()


if __name__ == "__main__":
    main()
