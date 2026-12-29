"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Original Author & Sole Intellectual Property Owner: Urban Flow
Any additions, modifications, or contributed files to this project automatically
and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Normalized Traffic Observation Input Layer:
Supports isolated Mode A (Real Camera / YOLOv8 Video Tracking) and Mode B (3D Simulation)
with strict junction ID validation, freshness checks, and duplicate suppression.
"""
from __future__ import annotations

import datetime
import hashlib
import logging
import math
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    from security_config import MAX_VEHICLE_COUNT
except ImportError:
    try:
        from backend.security_config import MAX_VEHICLE_COUNT
    except ImportError:
        MAX_VEHICLE_COUNT = 5000

try:
    from sim_bridge_contracts import (
        DEFAULT_MAX_AGE_SECONDS,
        VALID_APPROACHES,
        BoundedMessageStore,
        parse_timestamp,
        validate_freshness,
        validate_junction_state,
    )
except ImportError:
    from backend.sim_bridge_contracts import (
        DEFAULT_MAX_AGE_SECONDS,
        VALID_APPROACHES,
        BoundedMessageStore,
        parse_timestamp,
        validate_freshness,
        validate_junction_state,
    )

logger = logging.getLogger("urban_flow.traffic_input")

VALID_SOURCES = ("camera", "simulation")
DEFAULT_CORRIDOR_JUNCTIONS = ("INT_A", "INT_B", "INT_C", "INT_D")


def _normalize_approach(approach: str) -> str:
    raw = str(approach or "").strip().upper()
    if raw not in VALID_APPROACHES:
        raise ValueError(f"Invalid approach: {approach!r}. Must be one of {VALID_APPROACHES}.")
    return raw


def _epoch_to_iso(ts_epoch: float) -> str:
    return (
        datetime.datetime.fromtimestamp(ts_epoch, tz=datetime.timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _compute_fingerprint(source: str, junction_id: str, ts_epoch: float, approaches: Dict[str, dict]) -> str:
    canonical = {
        "source": source,
        "junction_id": junction_id,
        "ts": round(ts_epoch, 3),
        "approaches": {
            a: (
                approaches[a]["vehicle_count"],
                approaches[a]["queue_length"],
                approaches[a]["average_speed"],
            )
            for a in VALID_APPROACHES
        },
    }
    raw = repr(canonical).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


class TrafficInputManager:
    """
    Manages normalized traffic observations from Mode A (camera/video) and Mode B (simulation)
    with strict source isolation, junction validation, freshness checks, and duplicate suppression.
    """

    def __init__(
        self,
        valid_junctions: Iterable[str] = DEFAULT_CORRIDOR_JUNCTIONS,
        max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
    ) -> None:
        self._lock = threading.RLock()
        self._valid_junctions: tuple[str, ...] = tuple(valid_junctions)
        self._max_age_seconds: float = max(1.0, float(max_age_seconds))
        self._active_source: str = "camera"
        # Strictly isolated per-source stores: camera and simulation never mix
        self._stores: Dict[str, Dict[str, dict]] = {
            "camera": {},
            "simulation": {},
        }
        self._dedup = BoundedMessageStore(max_size=1024)

    @property
    def active_source(self) -> str:
        with self._lock:
            return self._active_source

    @property
    def valid_junctions(self) -> tuple[str, ...]:
        with self._lock:
            return self._valid_junctions

    def set_valid_junctions(self, junction_ids: Iterable[str]) -> tuple[str, ...]:
        cleaned = tuple(str(j).strip() for j in junction_ids if str(j).strip())
        if not cleaned:
            raise ValueError("valid_junctions cannot be empty")
        with self._lock:
            self._valid_junctions = cleaned
            return self._valid_junctions

    def set_active_source(self, source: str) -> str:
        src = str(source or "").strip().lower()
        if src not in VALID_SOURCES:
            raise ValueError(f"Unsupported traffic source {source!r}; must be 'camera' or 'simulation'.")
        with self._lock:
            self._active_source = src
            logger.info("Traffic input active source switched to %s", src)
            return self._active_source

    def _validate_junction_id(self, junction_id: str, expected_junction_id: Optional[str] = None) -> str:
        jid = str(junction_id or "").strip()
        if not jid or jid not in self._valid_junctions:
            raise ValueError(f"Unknown junction_id: {junction_id!r}. Valid junctions: {self._valid_junctions}")
        if expected_junction_id is not None and jid != expected_junction_id:
            raise ValueError(
                f"Junction ID mismatch: cannot assign observations from {jid!r} to {expected_junction_id!r}."
            )
        return jid

    def _build_bundle(
        self,
        *,
        junction_id: str,
        source: str,
        approaches: Dict[str, dict],
        timestamp: Any = None,
        observation_id: Optional[str] = None,
        expected_junction_id: Optional[str] = None,
        now_epoch: Optional[float] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Validate and normalize a 4-approach observation bundle for one junction. Stores nothing."""
        now = time.time() if now_epoch is None else float(now_epoch)
        src = str(source or "").strip().lower()
        if src not in VALID_SOURCES:
            raise ValueError(f"Invalid observation source: {source!r}")

        with self._lock:
            jid = self._validate_junction_id(junction_id, expected_junction_id=expected_junction_id)

            ts_val = now if timestamp is None else timestamp
            ok_ts, ts_epoch, ts_err = parse_timestamp(ts_val)
            if not ok_ts:
                raise ValueError(ts_err)
            ok_fresh, fresh_err = validate_freshness(ts_epoch, now, self._max_age_seconds)
            if not ok_fresh:
                raise ValueError(fresh_err)

            if not isinstance(approaches, dict):
                raise ValueError("approaches must be a dictionary keyed by NORTH, SOUTH, EAST, WEST")

            normalized_approaches: Dict[str, dict] = {}
            raw_upper = {str(k).strip().upper(): v for k, v in approaches.items()}
            missing = [a for a in VALID_APPROACHES if a not in raw_upper]
            if missing:
                raise ValueError(f"Missing approaches for {jid}: {', '.join(missing)}")

            for app in VALID_APPROACHES:
                entry = raw_upper[app]
                if not isinstance(entry, dict):
                    raise ValueError(f"Approach {app} observation must be an object")
                vc_raw = entry.get("vehicle_count")
                ql_raw = entry.get("queue_length", 0)
                spd_raw = entry.get("average_speed", 0.0)
                if isinstance(vc_raw, bool) or isinstance(ql_raw, bool) or isinstance(spd_raw, bool):
                    raise ValueError(f"Boolean values are not allowed in {app} metrics")
                try:
                    vc = int(vc_raw)
                    ql = int(ql_raw)
                    spd = float(spd_raw)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Invalid numeric metric for {app}: {exc}") from exc
                if vc < 0 or vc > MAX_VEHICLE_COUNT:
                    raise ValueError(f"vehicle_count for {app} out of bounds [0, {MAX_VEHICLE_COUNT}]")
                if ql < 0 or ql > MAX_VEHICLE_COUNT:
                    raise ValueError(f"queue_length for {app} out of bounds [0, {MAX_VEHICLE_COUNT}]")
                if not math.isfinite(spd) or spd < 0.0:
                    raise ValueError(f"average_speed for {app} must be finite and >= 0")

                normalized_approaches[app] = {
                    "junction_id": jid,
                    "approach": app,
                    "vehicle_count": vc,
                    "queue_length": ql,
                    "average_speed": round(spd, 2),
                    "timestamp": round(ts_epoch, 3),
                    "timestamp_iso": _epoch_to_iso(ts_epoch),
                    "source": src,
                }

            dedup_key = (
                str(observation_id).strip()
                if observation_id
                else f"{src}:{jid}:{_compute_fingerprint(src, jid, ts_epoch, normalized_approaches)}"
            )
            return {
                "observation_id": dedup_key,
                "junction_id": jid,
                "source": src,
                "timestamp": round(ts_epoch, 3),
                "timestamp_iso": _epoch_to_iso(ts_epoch),
                "approaches": normalized_approaches,
                "records": [normalized_approaches[a] for a in VALID_APPROACHES],
                "metadata": dict(metadata) if isinstance(metadata, dict) else {},
            }

    def _store_bundles(self, bundles: List[dict]) -> None:
        """Deduplicate and store all of them, or none (FM-3)."""
        with self._lock:
            seen: set[str] = set()
            for bundle in bundles:
                key = bundle["observation_id"]
                if key in seen or key in self._dedup:
                    raise ValueError(f"Duplicate/repeated observation rejected ({key})")
                seen.add(key)
            for bundle in bundles:
                self._dedup.check_and_record(bundle["observation_id"])
                self._stores[bundle["source"]][bundle["junction_id"]] = bundle

    def ingest_normalized_bundle(self, *, now_epoch: Optional[float] = None, **observation: Any) -> dict:
        """Validate, deduplicate, and store the observation of one junction. Takes the fields of _build_bundle."""
        now = time.time() if now_epoch is None else float(now_epoch)
        bundle = self._build_bundle(now_epoch=now, **observation)
        self._store_bundles([bundle])
        return self._annotate_freshness(bundle, now)

    def ingest_camera_analysis(
        self,
        *,
        junction_id: str,
        analysis_result: dict,
        timestamp: Any = None,
        observation_id: Optional[str] = None,
        expected_junction_id: Optional[str] = None,
        now_epoch: Optional[float] = None,
    ) -> dict:
        """
        Mode A: Convert output from existing YOLOv8 / video_tracker.py analysis
        into a normalized 4-approach junction observation bundle without modifying YOLO logic.
        """
        if not isinstance(analysis_result, dict):
            raise ValueError("analysis_result must be a dictionary")
        counts = analysis_result.get("counts")
        if not isinstance(counts, dict):
            raise ValueError("analysis_result missing 'counts' dictionary")

        dir_metrics = analysis_result.get("directional_metrics") or {}
        approaches: Dict[str, dict] = {}
        for title_dir in ("North", "South", "East", "West"):
            upper_dir = title_dir.upper()
            raw_count = counts.get(title_dir, counts.get(upper_dir))
            if raw_count is None:
                continue  # Caught as missing approach by ingest_normalized_bundle
            dm = dir_metrics.get(title_dir, dir_metrics.get(upper_dir, {}))
            if not isinstance(dm, dict):
                dm = {}
            queue_len = dm.get("stationary_vehicles", dm.get("peak_vehicles", raw_count))
            avg_spd = dm.get("average_speed_mps", 0.0)
            approaches[upper_dir] = {
                "vehicle_count": int(raw_count),
                "queue_length": int(queue_len) if queue_len is not None else 0,
                "average_speed": float(avg_spd) if avg_spd is not None else 0.0,
            }

        return self.ingest_normalized_bundle(
            junction_id=junction_id,
            source="camera",
            approaches=approaches,
            timestamp=timestamp,
            observation_id=observation_id,
            expected_junction_id=expected_junction_id,
            now_epoch=now_epoch,
            metadata={
                "analysis_provider": analysis_result.get("analysis_provider", "local-yolo-tracker"),
                "total_count": analysis_result.get("total_count"),
            },
        )

    def ingest_simulation_states(
        self,
        junction_states: List[dict],
        now_epoch: Optional[float] = None,
    ) -> List[dict]:
        """
        Mode B: Validate and ingest normalized JunctionState v1.0.0 payloads from TrafficSimulation.
        One invalid junction refuses all of them, so the store never holds half of a snapshot.
        """
        now = time.time() if now_epoch is None else float(now_epoch)
        bundles = self._simulation_bundles(junction_states, now)
        self._store_bundles(bundles)
        return [self._annotate_freshness(b, now) for b in bundles]

    def preview_simulation_states(self, junction_states: List[dict], now_epoch: Optional[float] = None) -> Dict[str, dict]:
        """What ingest_simulation_states would store, by junction. Changes nothing (FM-3)."""
        now = time.time() if now_epoch is None else float(now_epoch)
        return {b["junction_id"]: self._annotate_freshness(b, now) for b in self._simulation_bundles(junction_states, now)}

    def _simulation_bundles(self, junction_states: List[dict], now: float) -> List[dict]:
        if not isinstance(junction_states, list):
            raise ValueError("junction_states must be a list")
        bundles: List[dict] = []

        for item in junction_states:
            ok, err = validate_junction_state(item, self._valid_junctions, now_epoch=now, max_age_seconds=self._max_age_seconds)
            if not ok:
                raise ValueError(f"Invalid simulation state: {err}")

            approaches = {
                app: {
                    "vehicle_count": item["vehicle_counts_by_approach"][app],
                    "queue_length": item["queue_lengths_by_approach"][app],
                    "average_speed": item["average_speed_by_approach"][app],
                }
                for app in VALID_APPROACHES
            }
            bundle = self._build_bundle(
                junction_id=item["junction_id"],
                source="simulation",
                approaches=approaches,
                timestamp=item["timestamp"],
                now_epoch=now,
                metadata={
                    "current_signal_phase": item["current_signal_phase"],
                    "remaining_phase_time": item["remaining_phase_time"],
                },
            )
            bundles.append(bundle)
        return bundles

    def _annotate_freshness(self, bundle: dict, now_epoch: float) -> dict:
        age = max(0.0, round(now_epoch - float(bundle["timestamp"]), 3))
        is_fresh = age <= self._max_age_seconds
        copy = dict(bundle)
        copy["freshness_seconds"] = age
        copy["is_fresh"] = is_fresh
        copy["max_age_seconds"] = self._max_age_seconds
        return copy

    def get_junction_observations(
        self,
        junction_id: str,
        source: Optional[str] = None,
        now_epoch: Optional[float] = None,
    ) -> Optional[dict]:
        """Return observations for a single junction from ONLY the selected source (no mixing)."""
        now = time.time() if now_epoch is None else float(now_epoch)
        with self._lock:
            jid = self._validate_junction_id(junction_id)
            src = (source or self._active_source).strip().lower()
            if src not in VALID_SOURCES:
                raise ValueError(f"Invalid source: {src!r}")
            bundle = self._stores[src].get(jid)
            if not bundle:
                return None
            return self._annotate_freshness(bundle, now)

    def get_all_observations(
        self,
        source: Optional[str] = None,
        now_epoch: Optional[float] = None,
    ) -> dict:
        """Return all stored junction observations for ONLY the active or requested source."""
        now = time.time() if now_epoch is None else float(now_epoch)
        with self._lock:
            src = (source or self._active_source).strip().lower()
            if src not in VALID_SOURCES:
                raise ValueError(f"Invalid source: {src!r}")
            by_junction = {
                jid: self._annotate_freshness(bundle, now)
                for jid, bundle in self._stores[src].items()
                if jid in self._valid_junctions
            }
            return {
                "active_source": self._active_source,
                "queried_source": src,
                "max_age_seconds": self._max_age_seconds,
                "junctions": by_junction,
            }

    def get_source_status(self, now_epoch: Optional[float] = None) -> dict:
        """Return source isolation and per-junction freshness status."""
        now = time.time() if now_epoch is None else float(now_epoch)
        with self._lock:
            status_by_source: Dict[str, dict] = {}
            for src in VALID_SOURCES:
                status_by_source[src] = {
                    jid: {
                        "available": jid in self._stores[src],
                        "freshness_seconds": (
                            max(0.0, round(now - float(self._stores[src][jid]["timestamp"]), 3))
                            if jid in self._stores[src]
                            else None
                        ),
                        "is_fresh": (
                            (now - float(self._stores[src][jid]["timestamp"])) <= self._max_age_seconds
                            if jid in self._stores[src]
                            else False
                        ),
                        "timestamp_iso": (
                            self._stores[src][jid]["timestamp_iso"] if jid in self._stores[src] else None
                        ),
                    }
                    for jid in self._valid_junctions
                }
            return {
                "active_source": self._active_source,
                "valid_junctions": list(self._valid_junctions),
                "max_age_seconds": self._max_age_seconds,
                "sources": status_by_source,
            }
