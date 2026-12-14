"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Original Author & Sole Intellectual Property Owner: Urban Flow
Any additions, modifications, or contributed files to this project automatically
and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Multi-Junction Platoon Coordination Engine & Independent Signal Safety Guard.
Supports 3-4 consecutive junctions with travel-time uncertainty windows,
platoon retention/leakage modeling, cross-traffic fairness, per-cycle adjustment
limits, and fallback to the independent adaptive signal plan.
"""
from __future__ import annotations

import logging
import math
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

try:
    from services.planning import DIRECTIONS as TITLE_DIRECTIONS, calculate_green_times
except ImportError:
    try:
        from backend.services.planning import DIRECTIONS as TITLE_DIRECTIONS, calculate_green_times
    except ImportError:
        TITLE_DIRECTIONS = ("North", "South", "East", "West")
        calculate_green_times = None

try:
    from sim_bridge_contracts import (
        SCHEMA_VERSION,
        VALID_APPROACHES,
        BoundedMessageStore,
        parse_timestamp,
        validate_freshness,
    )
except ImportError:
    from backend.sim_bridge_contracts import (
        SCHEMA_VERSION,
        VALID_APPROACHES,
        BoundedMessageStore,
        parse_timestamp,
        validate_freshness,
    )

logger = logging.getLogger("urban_flow.corridor_coordinator")

CONFLICTING_AXIS = {
    "NORTH": ("EAST", "WEST"),
    "SOUTH": ("EAST", "WEST"),
    "EAST": ("NORTH", "SOUTH"),
    "WEST": ("NORTH", "SOUTH"),
}


@dataclass
class CorridorLink:
    source_junction: str
    destination_junction: str
    distance_m: float
    default_speed_mps: float = 12.5
    retention_lambda: float = 0.85


@dataclass
class CoordinatorConfig:
    corridor_order: List[str] = field(default_factory=lambda: ["INT_A", "INT_B", "INT_C", "INT_D"])
    links: Dict[Tuple[str, str], CorridorLink] = field(default_factory=dict)
    default_speed_mps: float = 12.5
    retention_lambda: float = 0.85
    t_startup_s: float = 2.0
    headway_h_s: float = 2.1
    speed_uncertainty_pct: float = 0.15
    min_green_s: float = 8.0
    max_green_s: float = 45.0
    yellow_s: float = 3.0
    all_red_s: float = 1.0
    fallback_green_budget_s: int = 120
    max_message_age_s: float = 15.0
    cross_traffic_fairness_queue: int = 8
    cross_traffic_fairness_ratio: float = 1.5
    max_adjustments_per_cycle: int = 1
    lookahead_s: float = 30.0

    def __post_init__(self) -> None:
        if len(self.corridor_order) < 3 or len(self.corridor_order) > 4:
            raise ValueError("corridor_order must contain 3 or 4 consecutive junctions.")
        if not (0.0 < self.retention_lambda <= 1.0):
            raise ValueError("retention_lambda must be in (0, 1].")
        if self.min_green_s < 5.0 or self.max_green_s <= self.min_green_s:
            raise ValueError("Invalid min_green_s / max_green_s bounds.")
        if self.yellow_s < 2.0 or self.all_red_s < 0.0:
            raise ValueError("Invalid yellow_s / all_red_s clearance bounds.")
        if not self.links:
            for i in range(len(self.corridor_order) - 1):
                a = self.corridor_order[i]
                b = self.corridor_order[i + 1]
                self.links[(a, b)] = CorridorLink(a, b, 120.0, self.default_speed_mps, self.retention_lambda)
                self.links[(b, a)] = CorridorLink(b, a, 120.0, self.default_speed_mps, self.retention_lambda)


def _fallback_adaptive_plan(counts_upper: Dict[str, int], green_budget: int) -> Dict[str, int]:
    """Compute independent adaptive green times using existing planning.py when available."""
    title_counts = {
        "North": int(counts_upper.get("NORTH", 0)),
        "South": int(counts_upper.get("SOUTH", 0)),
        "East": int(counts_upper.get("EAST", 0)),
        "West": int(counts_upper.get("WEST", 0)),
    }
    if calculate_green_times is not None:
        gt = calculate_green_times(title_counts, green_budget=green_budget)
        return {k.upper(): v for k, v in gt.items()}

    total = sum(title_counts.values())
    if total <= 0:
        per = max(5, green_budget // 4)
        return {a: per for a in VALID_APPROACHES}
    return {
        a: max(5, int(round(green_budget * counts_upper.get(a, 0) / total)))
        for a in VALID_APPROACHES
    }


class SignalSafetyGuard:
    """
    Independent safety validator for proposed coordination decisions.
    Never permits conflicting greens, skipped clearance, out-of-bounds green times,
    emergency preemption overrides, or multiple adjustments in the same cycle.
    """

    def __init__(self, config: CoordinatorConfig) -> None:
        self.config = config
        self._cycle_adjustments: Dict[Tuple[str, int], int] = {}

    def reset_cycle_tracking(self) -> None:
        self._cycle_adjustments.clear()

    def validate_proposal(
        self,
        proposal: dict,
        junction_state: dict,
        *,
        now_epoch: Optional[float] = None,
        record_on_approve: bool = True,
    ) -> Tuple[bool, str, Optional[dict]]:
        if not isinstance(proposal, dict) or not isinstance(junction_state, dict):
            return False, "Proposal and junction_state must be dictionaries.", None

        jid = proposal.get("junction_id")
        if jid not in self.config.corridor_order:
            return False, f"Unknown junction_id rejected by safety guard: {jid!r}", None

        now = time.time() if now_epoch is None else float(now_epoch)
        ok_ts, ts_epoch, ts_err = parse_timestamp(proposal.get("decision_timestamp"))
        if not ok_ts:
            return False, f"Malformed decision_timestamp: {ts_err}", None
        ok_fresh, fresh_err = validate_freshness(ts_epoch, now, self.config.max_message_age_s)
        if not ok_fresh:
            return False, fresh_err, None

        approach = str(proposal.get("approach", "")).upper()
        if approach not in VALID_APPROACHES:
            return False, f"Invalid approach: {approach!r}", None

        phase = str(proposal.get("proposed_phase", "")).upper()
        if phase not in ("GREEN", "YELLOW", "ALL_RED", "RED"):
            return False, f"Invalid proposed_phase: {phase!r}", None

        # Emergency priority cannot be overridden by normal coordination
        if junction_state.get("emergency_active"):
            return False, f"Rejected: active emergency preemption at {jid}.", None

        # Enforce yellow/all-red clearance when changing from a conflicting active phase
        active_approach = str(junction_state.get("active_approach", "")).upper()
        active_color = str(junction_state.get("active_color", "RED")).upper()
        clearance_skipped = bool(proposal.get("skip_clearance", False))
        if clearance_skipped:
            return False, "Safety violation: cannot skip yellow or all-red clearance.", None

        if phase == "GREEN" and active_approach in CONFLICTING_AXIS.get(approach, ()) and active_color in ("GREEN", "YELLOW"):
            return (
                False,
                f"Conflicting green blocked at {jid}: {active_approach} is currently {active_color}; yellow + all-red clearance required.",
                None,
            )

        # Enforce min/max green bounds
        try:
            dur = float(proposal.get("proposed_green_duration", 0.0))
        except (TypeError, ValueError):
            return False, "proposed_green_duration must be numeric.", None
        if not math.isfinite(dur):
            return False, "proposed_green_duration must be finite.", None
        if phase == "GREEN":
            if dur < self.config.min_green_s:
                return False, f"Green duration {dur:.2f}s below minimum {self.config.min_green_s:.2f}s.", None
            if dur > self.config.max_green_s:
                return False, f"Green duration {dur:.2f}s exceeds maximum {self.config.max_green_s:.2f}s.", None

        # Enforce at most max_adjustments_per_cycle per junction per cycle
        cycle_id = int(proposal.get("cycle_id", 0))
        used = self._cycle_adjustments.get((jid, cycle_id), 0)
        if used >= self.config.max_adjustments_per_cycle:
            return (
                False,
                f"Adjustment limit reached for {jid} in cycle {cycle_id} (max {self.config.max_adjustments_per_cycle}).",
                None,
            )

        if record_on_approve:
            self._cycle_adjustments[(jid, cycle_id)] = used + 1

        sanitized = {
            "schema_version": SCHEMA_VERSION,
            "message_id": proposal.get("message_id") or f"coord_{uuid.uuid4().hex[:12]}",
            "junction_id": jid,
            "approach": approach,
            "proposed_phase": phase,
            "proposed_green_duration": round(dur, 2),
            "decision_reason": str(proposal.get("decision_reason", "Platoon coordination")),
            "decision_timestamp": proposal["decision_timestamp"],
            "cycle_id": cycle_id,
            "yellow_clearance_s": self.config.yellow_s,
            "all_red_clearance_s": self.config.all_red_s,
        }
        return True, "Approved by SignalSafetyGuard", sanitized


class CorridorCoordinator:
    """Predictive multi-junction platoon coordination engine for 3-4 consecutive junctions."""

    def __init__(self, config: Optional[CoordinatorConfig] = None) -> None:
        self.config = config or CoordinatorConfig()
        self.safety_guard = SignalSafetyGuard(self.config)
        self._lock = threading.RLock()
        self._dedup = BoundedMessageStore(max_size=1024)
        self._junction_states: Dict[str, dict] = {}
        self._platoons: List[dict] = []

    def ingest_junction_state(self, state: dict, now_epoch: Optional[float] = None) -> dict:
        if not isinstance(state, dict):
            raise ValueError("Junction state must be a dictionary.")
        jid = state.get("junction_id")
        if jid not in self.config.corridor_order:
            raise ValueError(f"Unknown junction_id: {jid!r}")

        now = time.time() if now_epoch is None else float(now_epoch)
        ok_ts, ts_epoch, ts_err = parse_timestamp(state.get("timestamp", now))
        if not ok_ts:
            raise ValueError(ts_err)
        ok_fresh, fresh_err = validate_freshness(ts_epoch, now, self.config.max_message_age_s)
        if not ok_fresh:
            raise ValueError(fresh_err)

        mid = state.get("message_id")
        if mid and not self._dedup.check_and_record(str(mid)):
            raise ValueError(f"Duplicate junction state message_id rejected: {mid}")

        with self._lock:
            stored = dict(state)
            stored["_ts_epoch"] = ts_epoch
            self._junction_states[jid] = stored
            return stored

    def generate_platoon_release(
        self,
        *,
        source_junction: str,
        destination_junction: str,
        approach: str,
        vehicles_released: int,
        speed_mps: Optional[float] = None,
        release_time: Optional[float] = None,
        message_id: Optional[str] = None,
        retention_lambda: Optional[float] = None,
        now_epoch: Optional[float] = None,
    ) -> dict:
        """
        Generate and register a predictive platoon release event when corridor traffic receives green.
        Computes T_travel = L / v, ETA = t_release + T_travel, N_arr = lambda * N_out,
        T_need = t_startup + N_arr * h, and an arrival uncertainty window.
        """
        now = time.time() if now_epoch is None else float(now_epoch)
        if source_junction not in self.config.corridor_order:
            raise ValueError(f"Unknown source_junction: {source_junction!r}")
        if destination_junction not in self.config.corridor_order:
            raise ValueError(f"Unknown destination_junction: {destination_junction!r}")
        if source_junction == destination_junction:
            raise ValueError("source_junction and destination_junction must differ.")

        app = str(approach or "").upper()
        if app not in VALID_APPROACHES:
            raise ValueError(f"Invalid approach: {approach!r}")

        if isinstance(vehicles_released, bool) or int(vehicles_released) < 0:
            raise ValueError("vehicles_released must be >= 0")
        n_out = int(vehicles_released)

        link = self.config.links.get((source_junction, destination_junction))
        if link is None:
            # Compute cumulative distance along corridor_order if multi-hop
            i_src = self.config.corridor_order.index(source_junction)
            i_dst = self.config.corridor_order.index(destination_junction)
            step = 1 if i_dst > i_src else -1
            dist_m = 0.0
            for idx in range(i_src, i_dst, step):
                hop = self.config.links.get((self.config.corridor_order[idx], self.config.corridor_order[idx + step]))
                dist_m += hop.distance_m if hop else 120.0
            v_default = self.config.default_speed_mps
            lam_default = self.config.retention_lambda
        else:
            dist_m = link.distance_m
            v_default = link.default_speed_mps
            lam_default = link.retention_lambda

        v = float(v_default if speed_mps is None else speed_mps)
        if not math.isfinite(v) or v <= 0.0:
            raise ValueError(f"Invalid speed_mps: {speed_mps!r} (must be finite and > 0)")

        lam = float(lam_default if retention_lambda is None else retention_lambda)
        if not math.isfinite(lam) or lam <= 0.0 or lam > 1.0:
            raise ValueError(f"Invalid retention_lambda: {lam!r} (must be in (0, 1])")

        t_rel_raw = now if release_time is None else release_time
        ok_ts, t_rel, ts_err = parse_timestamp(t_rel_raw)
        if not ok_ts:
            raise ValueError(ts_err)
        ok_fresh, fresh_err = validate_freshness(t_rel, now, self.config.max_message_age_s)
        if not ok_fresh:
            raise ValueError(fresh_err)

        mid = str(message_id or f"plt_{uuid.uuid4().hex[:12]}")
        if not self._dedup.check_and_record(mid):
            raise ValueError(f"Duplicate platoon message_id rejected: {mid}")

        t_travel = dist_m / v
        eta = t_rel + t_travel

        unc = max(0.0, min(0.5, self.config.speed_uncertainty_pct))
        v_fast = v * (1.0 + unc)
        v_slow = max(1.0, v * (1.0 - unc))
        eta_early = t_rel + (dist_m / v_fast)
        eta_late = t_rel + (dist_m / v_slow)

        n_arr = lam * n_out
        t_need = self.config.t_startup_s + n_arr * self.config.headway_h_s

        event = {
            "schema_version": SCHEMA_VERSION,
            "message_id": mid,
            "source_junction": source_junction,
            "destination_junction": destination_junction,
            "approach": app,
            "release_time": round(t_rel, 3),
            "estimated_vehicle_count": n_out,
            "estimated_arrivals": round(n_arr, 2),
            "estimated_speed_mps": round(v, 3),
            "travel_distance_m": round(dist_m, 2),
            "travel_time_s": round(t_travel, 3),
            "estimated_arrival_time": round(eta, 3),
            "arrival_window": (round(eta_early, 3), round(eta_late + t_need, 3)),
            "required_clearance_s": round(t_need, 2),
            "retention_lambda": lam,
        }

        with self._lock:
            self._platoons.append(event)
            if len(self._platoons) > 256:
                self._platoons = self._platoons[-256:]
        return event

    def evaluate_corridor(
        self,
        *,
        now_epoch: Optional[float] = None,
        cycle_id: int = 1,
    ) -> Dict[str, dict]:
        """
        Evaluate all corridor junctions and return proposed decisions (validated by SignalSafetyGuard)
        with automatic fallback to the independent adaptive signal plan.
        """
        now = time.time() if now_epoch is None else float(now_epoch)
        results: Dict[str, dict] = {}

        with self._lock:
            # Prune expired platoons whose arrival window has fully passed
            self._platoons = [p for p in self._platoons if p["arrival_window"][1] >= now - 2.0]

            for jid in self.config.corridor_order:
                jstate = self._junction_states.get(jid, {
                    "junction_id": jid,
                    "vehicle_counts_by_approach": {a: 0 for a in VALID_APPROACHES},
                    "queue_lengths_by_approach": {a: 0 for a in VALID_APPROACHES},
                    "active_approach": "NORTH",
                    "active_color": "GREEN",
                    "current_green_duration": self.config.min_green_s,
                    "remaining_phase_time": 10.0,
                })

                counts = jstate.get("vehicle_counts_by_approach", {a: 0 for a in VALID_APPROACHES})
                queues = jstate.get("queue_lengths_by_approach", {a: 0 for a in VALID_APPROACHES})
                fallback_plan = _fallback_adaptive_plan(counts, self.config.fallback_green_budget_s)

                incoming = [
                    p for p in self._platoons
                    if p["destination_junction"] == jid
                    and p["arrival_window"][0] <= now + self.config.lookahead_s
                    and p["arrival_window"][1] >= now
                    and p["estimated_arrivals"] > 0.0
                ]

                if not incoming:
                    results[jid] = {
                        "junction_id": jid,
                        "mode": "FALLBACK_ADAPTIVE",
                        "approved": True,
                        "reason": "No incoming platoon; using independent adaptive plan.",
                        "fallback_plan": fallback_plan,
                        "proposal": None,
                    }
                    continue

                # Select highest-demand incoming platoon for this junction
                platoon = max(incoming, key=lambda p: p["estimated_arrivals"])
                target_app = platoon["approach"]

                # Cross-traffic fairness check: prevent starving heavy cross streets
                cross_apps = CONFLICTING_AXIS[target_app]
                cross_queue = sum(int(queues.get(a, 0)) for a in cross_apps)
                cross_count = sum(int(counts.get(a, 0)) for a in cross_apps)
                if (
                    cross_queue >= self.config.cross_traffic_fairness_queue
                    or cross_count >= self.config.cross_traffic_fairness_ratio * max(1.0, platoon["estimated_arrivals"])
                ):
                    results[jid] = {
                        "junction_id": jid,
                        "mode": "FAIRNESS_HOLD_ADAPTIVE",
                        "approved": True,
                        "reason": (
                            f"Cross-traffic fairness active ({cross_apps}: queue={cross_queue}, count={cross_count}); "
                            "green extension withheld to prevent cross-traffic starvation."
                        ),
                        "fallback_plan": fallback_plan,
                        "platoon": platoon,
                        "proposal": None,
                    }
                    continue

                active_app = str(jstate.get("active_approach", "")).upper()
                active_color = str(jstate.get("active_color", "RED")).upper()
                cur_green = float(jstate.get("current_green_duration", self.config.min_green_s))

                # Recommend green extension if platoon approach is currently green, or safe phase target
                if active_app == target_app and active_color == "GREEN":
                    # Extend enough to cover arrival window tail without exceeding max_green_s
                    needed_total = max(self.config.min_green_s, platoon["required_clearance_s"] + cur_green * 0.5)
                    proposed_dur = min(self.config.max_green_s, max(self.config.min_green_s, needed_total))
                    action = "GREEN_EXTENSION"
                else:
                    proposed_dur = min(
                        self.config.max_green_s,
                        max(self.config.min_green_s, platoon["required_clearance_s"]),
                    )
                    action = "PHASE_ADJUSTMENT"

                raw_proposal = {
                    "schema_version": SCHEMA_VERSION,
                    "message_id": f"dec_{jid}_{cycle_id}_{uuid.uuid4().hex[:8]}",
                    "junction_id": jid,
                    "approach": target_app,
                    "proposed_phase": "GREEN",
                    "proposed_green_duration": round(proposed_dur, 2),
                    "decision_reason": f"{action} for platoon {platoon['message_id']} (N_arr={platoon['estimated_arrivals']})",
                    "decision_timestamp": now,
                    "cycle_id": cycle_id,
                }

                approved, guard_reason, sanitized = self.safety_guard.validate_proposal(
                    raw_proposal,
                    jstate,
                    now_epoch=now,
                    record_on_approve=True,
                )

                results[jid] = {
                    "junction_id": jid,
                    "mode": action if approved else "FALLBACK_ADAPTIVE",
                    "approved": approved,
                    "reason": guard_reason,
                    "fallback_plan": fallback_plan,
                    "platoon": platoon,
                    "proposal": sanitized if approved else None,
                    "rejected_proposal": None if approved else raw_proposal,
                }

        return results
