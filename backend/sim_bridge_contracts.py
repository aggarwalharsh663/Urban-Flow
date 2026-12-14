"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Original Author & Sole Intellectual Property Owner: Urban Flow
Any additions, modifications, or contributed files to this project automatically
and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Versioned local communication contracts (v1.0.0) shared with TrafficSimulation.
"""
from __future__ import annotations

import collections
import datetime
import math
import os
import re
import secrets
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

SCHEMA_VERSION = "1.0.0"

LOCALHOST_HOSTS = {"127.0.0.1", "localhost", "::1"}
BRIDGE_TOKEN_ENV = "URBANFLOW_BRIDGE_TOKEN"
MIN_BRIDGE_TOKEN_LEN = 32
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{32,256}$")
VALID_APPROACHES = ("NORTH", "SOUTH", "EAST", "WEST")
VALID_PROPOSED_PHASES = ("GREEN", "YELLOW", "RED", "ALL_RED", "EMERGENCY_GREEN")
VALID_EMERGENCY_VEHICLES = ("Ambulance", "Fire Truck", "Police")
VALID_CONFIRMATION_STATUSES = ("PENDING", "CONFIRMED", "REJECTED", "CLEARED")
VALID_CONTROL_ACTIONS = ("start", "pause", "resume", "stop")

DEFAULT_MAX_AGE_SECONDS = 15.0
DEFAULT_MAX_FUTURE_SKEW_SECONDS = 5.0


def assert_localhost_url(url: str) -> str:
    """Enforce that the bridge communicates exclusively over localhost HTTP."""
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme != "http" or (parsed.hostname or "").lower() not in LOCALHOST_HOSTS:
        raise ValueError(f"Non-localhost bridge URL rejected: {url!r}")
    return url.rstrip("/")


def default_bridge_token_path() -> Path:
    base = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local") if sys.platform == "win32" else str(Path.home() / ".local" / "share")
    return Path(base) / "UrbanFlow" / ".bridge_token"


def is_valid_bridge_token(token: Any) -> bool:
    return isinstance(token, str) and bool(_TOKEN_RE.fullmatch(token.strip()))


def _secure_bridge_path(path: Path) -> None:
    if not path.exists():
        return
    if sys.platform == "win32":
        username = os.environ.get("USERNAME") or os.environ.get("USER")
        if username:
            perm = f"{username}:(OI)(CI)(F)" if path.is_dir() else f"{username}:(R,W)"
            subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", perm],
                capture_output=True,
                check=False,
            )
    elif hasattr(os, "chmod"):
        os.chmod(path, 0o700 if path.is_dir() else 0o600)


def get_or_create_bridge_token(token_path: Optional[Path] = None, rotate: bool = False) -> str:
    """
    Retrieve or cryptographically generate the shared localhost bridge token.
    Fails closed (raises RuntimeError/ValueError) if provisioning or storage fails.
    """
    if not rotate:
        env_tok = os.getenv(BRIDGE_TOKEN_ENV)
        if env_tok is not None:
            cleaned = env_tok.strip()
            if not is_valid_bridge_token(cleaned):
                raise ValueError(f"{BRIDGE_TOKEN_ENV} is malformed or shorter than {MIN_BRIDGE_TOKEN_LEN} characters")
            return cleaned

    path = Path(token_path) if token_path is not None else default_bridge_token_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _secure_bridge_path(path.parent)
        if not rotate and path.is_file():
            existing = path.read_text(encoding="utf-8").strip()
            if not is_valid_bridge_token(existing):
                raise ValueError("Stored bridge token is malformed; refusing insecure fallback")
            _secure_bridge_path(path)
            return existing

        new_tok = secrets.token_urlsafe(32)
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(new_tok, encoding="utf-8")
        _secure_bridge_path(tmp_path)
        tmp_path.replace(path)
        _secure_bridge_path(path)
        return new_tok
    except ValueError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Failed to provision/read bridge token at {path}: {exc}") from exc


def rotate_bridge_token(token_path: Optional[Path] = None) -> str:
    return get_or_create_bridge_token(token_path=token_path, rotate=True)


def new_message_id(prefix: str = "msg") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def parse_timestamp(value: Any) -> Tuple[bool, float, str]:
    if isinstance(value, bool) or value is None:
        return False, 0.0, "Timestamp must be a finite number or ISO-8601 string"
    if isinstance(value, (int, float)):
        num = float(value)
        if not math.isfinite(num) or num <= 0.0:
            return False, 0.0, "Numeric timestamp must be finite and > 0"
        return True, num, ""
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return False, 0.0, "Timestamp string cannot be empty"
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.datetime.fromisoformat(raw)
        except ValueError:
            return False, 0.0, f"Malformed ISO-8601 timestamp: {value}"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return True, dt.timestamp(), ""
    return False, 0.0, "Unsupported timestamp type"


def validate_freshness(
    ts_epoch: float,
    now_epoch: float,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
    max_future_skew: float = DEFAULT_MAX_FUTURE_SKEW_SECONDS,
) -> Tuple[bool, str]:
    age = now_epoch - ts_epoch
    if age > max_age_seconds:
        return False, f"Stale/delayed message rejected (age={age:.2f}s > {max_age_seconds:.2f}s)"
    if -age > max_future_skew:
        return False, f"Future-dated timestamp rejected (skew={-age:.2f}s > {max_future_skew:.2f}s)"
    return True, ""


def _validate_approach_map(
    mapping: Any,
    field_name: str,
    allow_float: bool = False,
) -> Tuple[bool, Dict[str, float | int], str]:
    if not isinstance(mapping, dict):
        return False, {}, f"{field_name} must be an object"
    out: Dict[str, float | int] = {}
    for app in VALID_APPROACHES:
        if app not in mapping:
            return False, {}, f"{field_name} missing approach {app}"
        val = mapping[app]
        if isinstance(val, bool):
            return False, {}, f"{field_name}.{app} cannot be boolean"
        try:
            num = float(val) if allow_float else int(val)
        except (TypeError, ValueError):
            return False, {}, f"{field_name}.{app} must be numeric"
        if not math.isfinite(num) or num < 0:
            return False, {}, f"{field_name}.{app} must be >= 0"
        out[app] = round(num, 3) if allow_float else int(num)
    return True, out, ""


def validate_junction_state(
    payload: Any,
    valid_junctions: Iterable[str],
    now_epoch: Optional[float] = None,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
) -> Tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Payload must be a JSON object"
    if payload.get("schema_version") != SCHEMA_VERSION:
        return False, f"Unsupported schema_version: {payload.get('schema_version')}"
    jid = payload.get("junction_id")
    if jid not in set(valid_junctions):
        return False, f"Unknown junction_id: {jid}"

    ok_ts, ts_epoch, ts_err = parse_timestamp(payload.get("timestamp"))
    if not ok_ts:
        return False, ts_err
    if now_epoch is not None:
        ok_fresh, fresh_err = validate_freshness(ts_epoch, now_epoch, max_age_seconds)
        if not ok_fresh:
            return False, fresh_err

    for fname, is_float in (
        ("vehicle_counts_by_approach", False),
        ("queue_lengths_by_approach", False),
        ("average_speed_by_approach", True),
    ):
        ok_map, _, err = _validate_approach_map(payload.get(fname), fname, allow_float=is_float)
        if not ok_map:
            return False, err

    phase = str(payload.get("current_signal_phase", "")).strip()
    if not phase:
        return False, "current_signal_phase is required"
    rem = payload.get("remaining_phase_time")
    if isinstance(rem, bool):
        return False, "remaining_phase_time cannot be boolean"
    try:
        rem_f = float(rem)
    except (TypeError, ValueError):
        return False, "remaining_phase_time must be numeric"
    if not math.isfinite(rem_f) or rem_f < 0.0:
        return False, "remaining_phase_time must be >= 0"
    return True, ""


def validate_signal_decision(
    payload: Any,
    valid_junctions: Iterable[str],
    now_epoch: Optional[float] = None,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
) -> Tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Payload must be a JSON object"
    if payload.get("schema_version") != SCHEMA_VERSION:
        return False, f"Unsupported schema_version: {payload.get('schema_version')}"
    mid = str(payload.get("message_id", "")).strip()
    if not mid or len(mid) > 128:
        return False, "Valid message_id (1-128 chars) is required"
    if payload.get("junction_id") not in set(valid_junctions):
        return False, f"Unknown junction_id: {payload.get('junction_id')}"
    if str(payload.get("approach", "")).upper() not in VALID_APPROACHES:
        return False, f"Invalid approach: {payload.get('approach')}"
    phase = str(payload.get("proposed_phase", "")).upper()
    if phase not in VALID_PROPOSED_PHASES:
        return False, f"Invalid proposed_phase: {phase}"
    dur_raw = payload.get("proposed_green_duration")
    if isinstance(dur_raw, bool):
        return False, "proposed_green_duration cannot be boolean"
    try:
        dur = float(dur_raw)
    except (TypeError, ValueError):
        return False, "proposed_green_duration must be numeric"
    if not math.isfinite(dur) or dur < 0.0 or dur > 90.0:
        return False, "proposed_green_duration must be in [0, 90] seconds"
    if phase in ("GREEN", "EMERGENCY_GREEN") and dur < 3.0:
        return False, "GREEN phase requires proposed_green_duration >= 3.0s"
    reason = str(payload.get("decision_reason", "")).strip()
    if not reason or len(reason) > 256:
        return False, "decision_reason (1-256 chars) is required"
    ok_ts, ts_epoch, ts_err = parse_timestamp(payload.get("decision_timestamp"))
    if not ok_ts:
        return False, ts_err
    if now_epoch is not None:
        ok_fresh, fresh_err = validate_freshness(ts_epoch, now_epoch, max_age_seconds)
        if not ok_fresh:
            return False, fresh_err
    return True, ""


def validate_platoon_event(
    payload: Any,
    valid_junctions: Iterable[str],
    now_epoch: Optional[float] = None,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
) -> Tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Payload must be a JSON object"
    if payload.get("schema_version") != SCHEMA_VERSION:
        return False, f"Unsupported schema_version: {payload.get('schema_version')}"
    mid = str(payload.get("message_id", "")).strip()
    if not mid or len(mid) > 128:
        return False, "Valid message_id (1-128 chars) is required"
    jset = set(valid_junctions)
    src = payload.get("source_junction")
    dst = payload.get("destination_junction")
    if src not in jset:
        return False, f"Unknown source_junction: {src}"
    if dst not in jset:
        return False, f"Unknown destination_junction: {dst}"
    if src == dst:
        return False, "source_junction and destination_junction must differ"
    ok_rel, rel_epoch, rel_err = parse_timestamp(payload.get("release_time"))
    if not ok_rel:
        return False, f"Invalid release_time: {rel_err}"
    ok_arr, arr_epoch, arr_err = parse_timestamp(payload.get("estimated_arrival_time"))
    if not ok_arr:
        return False, f"Invalid estimated_arrival_time: {arr_err}"
    if arr_epoch < rel_epoch:
        return False, "estimated_arrival_time cannot be earlier than release_time"
    if now_epoch is not None:
        ok_fresh, fresh_err = validate_freshness(rel_epoch, now_epoch, max_age_seconds)
        if not ok_fresh:
            return False, fresh_err
    try:
        cnt = int(payload.get("estimated_vehicle_count"))
        spd = float(payload.get("estimated_speed_mps"))
        dist = float(payload.get("travel_distance_m"))
    except (TypeError, ValueError):
        return False, "Platoon numeric fields are invalid"
    if cnt < 0 or not math.isfinite(spd) or spd <= 0.0 or not math.isfinite(dist) or dist <= 0.0:
        return False, "Platoon count >= 0, speed > 0, and distance > 0 required"
    return True, ""


def validate_emergency_event(
    payload: Any,
    valid_junctions: Iterable[str],
    now_epoch: Optional[float] = None,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
) -> Tuple[bool, str]:
    if not isinstance(payload, dict):
        return False, "Payload must be a JSON object"
    if payload.get("schema_version") != SCHEMA_VERSION:
        return False, f"Unsupported schema_version: {payload.get('schema_version')}"
    mid = str(payload.get("message_id", "")).strip()
    eid = str(payload.get("emergency_id", "")).strip()
    if not mid or not eid:
        return False, "message_id and emergency_id are required"
    if payload.get("vehicle_type") not in VALID_EMERGENCY_VEHICLES:
        return False, f"Invalid vehicle_type: {payload.get('vehicle_type')}"
    jset = set(valid_junctions)
    if payload.get("source_junction") not in jset:
        return False, f"Unknown source_junction: {payload.get('source_junction')}"
    route = payload.get("destination_route")
    if not isinstance(route, list) or not route or any(r not in jset for r in route):
        return False, "destination_route must be a non-empty list of valid junction IDs"
    if str(payload.get("approach", "")).upper() not in VALID_APPROACHES:
        return False, f"Invalid approach: {payload.get('approach')}"
    ok_ts, ts_epoch, ts_err = parse_timestamp(payload.get("estimated_arrival_time"))
    if not ok_ts:
        return False, ts_err
    if now_epoch is not None and (now_epoch - ts_epoch) > max_age_seconds:
        return False, "Stale emergency event rejected"
    try:
        conf = float(payload.get("confidence"))
    except (TypeError, ValueError):
        return False, "confidence must be numeric"
    if not math.isfinite(conf) or conf < 0.0 or conf > 1.0:
        return False, "confidence must be between 0.0 and 1.0"
    if payload.get("confirmation_status") not in VALID_CONFIRMATION_STATUSES:
        return False, f"Invalid confirmation_status: {payload.get('confirmation_status')}"
    return True, ""


class BoundedMessageStore:
    def __init__(self, max_size: int = 512) -> None:
        self._max_size = max(16, int(max_size))
        self._order: collections.deque[str] = collections.deque()
        self._seen: set[str] = set()
        self._lock = threading.Lock()

    def check_and_record(self, message_id: str) -> bool:
        with self._lock:
            if message_id in self._seen:
                return False
            if len(self._order) >= self._max_size:
                oldest = self._order.popleft()
                self._seen.discard(oldest)
            self._order.append(message_id)
            self._seen.add(message_id)
            return True

    def clear(self) -> None:
        with self._lock:
            self._order.clear()
            self._seen.clear()
