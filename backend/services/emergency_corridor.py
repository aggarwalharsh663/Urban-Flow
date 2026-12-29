"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Original Author & Sole Intellectual Property Owner: Urban Flow
Any additions, modifications, or contributed files to this project automatically
and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Multi-Junction Emergency Vehicle Priority Coordinator:
- Downstream route & per-junction ETA calculation
- Queue clearance estimation
- Multi-ambulance conflict resolution (compatible vs conflicting routes, dynamic ETA re-sort)
- Bounded preemption, mandatory yellow/all-red/pedestrian clearance, and safe timeout release
- Full decision audit log
"""
from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

try:
    from sim_bridge_contracts import VALID_APPROACHES, parse_timestamp
except ImportError:
    from backend.sim_bridge_contracts import VALID_APPROACHES, parse_timestamp

logger = logging.getLogger("urban_flow.emergency_corridor")

CONFLICTING_AXIS = {
    "NORTH": ("EAST", "WEST"),
    "SOUTH": ("EAST", "WEST"),
    "EAST": ("NORTH", "SOUTH"),
    "WEST": ("NORTH", "SOUTH"),
}


@dataclass
class EmergencyCorridorConfig:
    corridor_order: List[str] = field(default_factory=lambda: ["INT_A", "INT_B", "INT_C", "INT_D"])
    link_distances_m: Dict[Tuple[str, str], float] = field(default_factory=dict)
    ambulance_speed_mps: float = 18.0
    t_startup_s: float = 2.0
    headway_h_s: float = 2.0
    yellow_s: float = 3.0
    all_red_s: float = 1.0
    pedestrian_clearance_s: float = 4.0
    max_preemption_s: float = 35.0
    preemption_cooldown_s: float = 20.0  # normal signals for at least this long after max_preemption_s (FM-3)
    emergency_timeout_s: float = 40.0
    prep_lead_time_s: float = 15.0

    def __post_init__(self) -> None:
        if not self.link_distances_m:
            for i in range(len(self.corridor_order) - 1):
                a, b = self.corridor_order[i], self.corridor_order[i + 1]
                self.link_distances_m[(a, b)] = 120.0
                self.link_distances_m[(b, a)] = 120.0


class EmergencyCorridorCoordinator:
    """Coordinates safe emergency preemption across 3-4 consecutive junctions."""

    def __init__(self, config: Optional[EmergencyCorridorConfig] = None) -> None:
        self.config = config or EmergencyCorridorConfig()
        self._lock = threading.RLock()
        self._active: Dict[str, dict] = {}
        self._preemption_started_at: Dict[str, float] = {}
        self._cooldown_until: Dict[str, float] = {}
        self._last_priority: Dict[str, tuple] = {}  # what was logged last for each junction
        self.decision_log: List[dict] = []

    def _log_decision(self, now: float, action: str, details: dict) -> None:
        entry = {"timestamp": round(now, 3), "action": action, **details}
        self.decision_log.append(entry)
        if len(self.decision_log) > 500:
            self.decision_log = self.decision_log[-500:]

    def _compute_route_etas(self, route: List[str], base_eta: float) -> Dict[str, float]:
        etas: Dict[str, float] = {}
        if not route:
            return etas
        etas[route[0]] = round(base_eta, 3)
        cum_t = 0.0
        spd = max(5.0, float(self.config.ambulance_speed_mps))
        for i in range(len(route) - 1):
            dist = self.config.link_distances_m.get((route[i], route[i + 1]), 120.0)
            cum_t += dist / spd
            etas[route[i + 1]] = round(base_eta + cum_t, 3)
        return etas

    def receive_emergency_event(self, event: dict, now_epoch: Optional[float] = None) -> dict:
        """Validate and register/update an emergency event (from camera or simulation)."""
        if not isinstance(event, dict):
            raise ValueError("Emergency event must be a dictionary.")
        now = time.time() if now_epoch is None else float(now_epoch)

        eid = str(event.get("emergency_id", "")).strip()
        if not eid:
            raise ValueError("emergency_id is required.")

        src = str(event.get("source", "simulation")).strip().lower()
        if src not in ("camera", "simulation"):
            raise ValueError(f"Invalid emergency source: {src!r}")

        src_j = event.get("source_junction")
        if src_j not in self.config.corridor_order:
            raise ValueError(f"Unknown source_junction: {src_j!r}")

        route = event.get("destination_route")
        if not isinstance(route, list) or not route or any(j not in self.config.corridor_order for j in route):
            raise ValueError("destination_route must be a non-empty list of valid corridor junctions.")

        app = str(event.get("approach", "")).strip().upper()
        if app not in VALID_APPROACHES:
            raise ValueError(f"Invalid approach: {app!r}")

        conf = float(event.get("confidence", 0.0))
        if not math.isfinite(conf) or conf < 0.0 or conf > 1.0:
            raise ValueError("confidence must be in [0, 1].")

        status = str(event.get("confirmation_status", "PENDING")).strip().upper()
        ok_ts, eta_epoch, ts_err = parse_timestamp(event.get("estimated_arrival_time", now))
        if not ok_ts:
            raise ValueError(f"Invalid estimated_arrival_time: {ts_err}")

        with self._lock:
            if status in ("REJECTED", "LOST", "CLEARED"):
                existed = eid in self._active
                self._active.pop(eid, None)
                self._log_decision(now, f"EMERGENCY_{status}", {"emergency_id": eid, "source": src, "was_active": existed})
                return {"emergency_id": eid, "status": status, "active": False}

            if status == "PENDING":
                self._log_decision(now, "EMERGENCY_PENDING", {"emergency_id": eid, "source": src, "confidence": conf})
                return {"emergency_id": eid, "status": "PENDING", "active": False}

            if status != "CONFIRMED":
                raise ValueError(f"Unsupported confirmation_status: {status!r}")

            existing = self._active.get(eid)
            activated_at = existing["activated_at"] if existing else now
            route_etas = self._compute_route_etas(route, eta_epoch)

            record = {
                "emergency_id": eid,
                "vehicle_type": event.get("vehicle_type", "Ambulance"),
                "source": src,
                "current_junction": src_j,
                "destination_route": list(route),
                "passed_junctions": list(existing["passed_junctions"]) if existing else [],
                "approach": app,
                "confidence": conf,
                "confirmation_status": "CONFIRMED",
                "activated_at": activated_at,
                "last_updated": now,
                "route_etas": route_etas,
                "stopped": False,
            }
            self._active[eid] = record
            self._log_decision(
                now,
                "EMERGENCY_CONFIRMED",
                {"emergency_id": eid, "source": src, "route": route, "approach": app, "route_etas": route_etas},
            )
            return {"emergency_id": eid, "status": "CONFIRMED", "active": True, "route_etas": route_etas}

    def update_ambulance_progress(
        self,
        emergency_id: str,
        *,
        current_junction: Optional[str] = None,
        new_route: Optional[List[str]] = None,
        new_eta_epoch: Optional[float] = None,
        stopped: Optional[bool] = None,
        passed_junction: Optional[str] = None,
        now_epoch: Optional[float] = None,
    ) -> dict:
        """Update ETA, route, stop status, or junction passage for an active confirmed ambulance."""
        now = time.time() if now_epoch is None else float(now_epoch)
        with self._lock:
            rec = self._active.get(emergency_id)
            if not rec:
                raise ValueError(f"Unknown or inactive emergency_id: {emergency_id!r}")

            rec["last_updated"] = now
            if passed_junction and passed_junction not in rec["passed_junctions"]:
                rec["passed_junctions"].append(passed_junction)
                self._log_decision(now, "JUNCTION_PASSED", {"emergency_id": emergency_id, "junction_id": passed_junction})

            if current_junction:
                if current_junction not in self.config.corridor_order:
                    raise ValueError(f"Unknown junction: {current_junction!r}")
                rec["current_junction"] = current_junction

            if new_route is not None:
                if not new_route or any(j not in self.config.corridor_order for j in new_route):
                    raise ValueError("new_route must contain valid corridor junctions.")
                rec["destination_route"] = list(new_route)
                base_eta = new_eta_epoch if new_eta_epoch is not None else now + 5.0
                rec["route_etas"] = self._compute_route_etas(rec["destination_route"], base_eta)
                self._log_decision(
                    now,
                    "ROUTE_CHANGED",
                    {"emergency_id": emergency_id, "new_route": rec["destination_route"], "route_etas": rec["route_etas"]},
                )
            elif new_eta_epoch is not None:
                remaining = [j for j in rec["destination_route"] if j not in rec["passed_junctions"]]
                rec["route_etas"] = self._compute_route_etas(remaining or rec["destination_route"], new_eta_epoch)
                self._log_decision(now, "ETA_UPDATED", {"emergency_id": emergency_id, "route_etas": rec["route_etas"]})

            if stopped is not None:
                rec["stopped"] = bool(stopped)
                if rec["stopped"]:
                    self._log_decision(now, "AMBULANCE_STOPPED", {"emergency_id": emergency_id})

            # If ambulance has passed all junctions on its route, release priority
            remaining = [j for j in rec["destination_route"] if j not in rec["passed_junctions"]]
            if not remaining:
                self._active.pop(emergency_id, None)
                self._log_decision(now, "EMERGENCY_COMPLETED_RELEASED", {"emergency_id": emergency_id})
                return {"emergency_id": emergency_id, "active": False, "released": True}

            return {"emergency_id": emergency_id, "active": True, "remaining_route": remaining, "route_etas": rec["route_etas"]}

    def evaluate_priority(
        self,
        junction_states: Dict[str, dict],
        now_epoch: Optional[float] = None,
    ) -> Dict[str, dict]:
        """
        Evaluate emergency priority across all corridor junctions.
        Resolves multi-ambulance conflicts, enforces mandatory clearance, and restores
        normal adaptive coordination when emergencies clear or time out.
        """
        now = time.time() if now_epoch is None else float(now_epoch)
        decisions: Dict[str, dict] = {}

        with self._lock:
            # 1. Timeout stale / stopped / over-limit emergencies safely
            to_expire = []
            for eid, rec in self._active.items():
                age_since_update = now - rec["last_updated"]
                total_active = now - rec["activated_at"]
                if age_since_update > self.config.emergency_timeout_s or total_active > self.config.emergency_timeout_s:
                    to_expire.append(eid)
            for eid in to_expire:
                self._active.pop(eid, None)
                self._log_decision(now, "EMERGENCY_TIMEOUT_RELEASED", {"emergency_id": eid})

            # 2. Evaluate each junction independently with conflict resolution
            for jid in self.config.corridor_order:
                jstate = junction_states.get(jid, {})
                queues = jstate.get("queue_lengths_by_approach", {})
                active_app = str(jstate.get("active_approach", "")).upper()
                active_color = str(jstate.get("active_color", "RED")).upper()

                candidates = []
                for eid, rec in self._active.items():
                    if jid in rec["passed_junctions"] or jid not in rec["destination_route"]:
                        continue
                    if rec["stopped"]:
                        continue
                    eta = rec["route_etas"].get(jid, now + 999.0)
                    time_to_eta = eta - now
                    if time_to_eta <= self.config.prep_lead_time_s:
                        candidates.append((eta, rec["activated_at"], rec))

                if not candidates:
                    self._preemption_started_at.pop(jid, None)
                    self._last_priority.pop(jid, None)
                    decisions[jid] = {
                        "junction_id": jid,
                        "mode": "NORMAL_ADAPTIVE",
                        "emergency_active": False,
                        "priority_approach": None,
                        "compatible_emergencies": [],
                        "deferred_emergencies": [],
                    }
                    continue

                # After the limit the other roads get their turn first, also if the emergency is still there
                if now < self._cooldown_until.get(jid, now):
                    decisions[jid] = {
                        "junction_id": jid,
                        "mode": "NORMAL_ADAPTIVE",
                        "emergency_active": False,
                        "reason": "Normal adaptive cycle after the emergency preemption limit.",
                        "priority_approach": None,
                        "compatible_emergencies": [],
                        "deferred_emergencies": [],
                    }
                    continue

                # Bounded preemption hold check to prevent indefinite starvation
                hold_start = self._preemption_started_at.setdefault(jid, now)
                hold_elapsed = now - hold_start
                if hold_elapsed > self.config.max_preemption_s:
                    self._preemption_started_at.pop(jid, None)
                    self._last_priority.pop(jid, None)
                    self._cooldown_until[jid] = now + self.config.preemption_cooldown_s
                    self._log_decision(now, "PREEMPTION_BOUND_RELEASE", {"junction_id": jid, "hold_elapsed_s": round(hold_elapsed, 2)})
                    decisions[jid] = {
                        "junction_id": jid,
                        "mode": "NORMAL_ADAPTIVE",
                        "emergency_active": False,
                        "reason": "Bounded emergency preemption limit reached; restoring normal adaptive cycle.",
                        "priority_approach": None,
                        "compatible_emergencies": [],
                        "deferred_emergencies": [],
                    }
                    continue

                # Prioritize by lowest ETA, then earliest activation
                candidates.sort(key=lambda item: (item[0], item[1]))
                win_eta, _, winner = candidates[0]
                win_app = winner["approach"]

                compatible = [winner["emergency_id"]]
                deferred = []
                for _, _, other in candidates[1:]:
                    if other["approach"] == win_app:
                        compatible.append(other["emergency_id"])
                    else:
                        deferred.append({
                            "emergency_id": other["emergency_id"],
                            "approach": other["approach"],
                            "reason": f"Conflicting route with {winner['emergency_id']} ({win_app})",
                        })

                q_len = int(queues.get(win_app, 0))
                t_clear = self.config.t_startup_s + q_len * self.config.headway_h_s
                needs_clearance = (
                    active_app in CONFLICTING_AXIS.get(win_app, ())
                    and active_color in ("GREEN", "YELLOW")
                )

                decisions[jid] = {
                    "junction_id": jid,
                    "mode": "EMERGENCY_PRIORITY",
                    "emergency_active": True,
                    "winning_emergency_id": winner["emergency_id"],
                    "source": winner["source"],
                    "priority_approach": win_app,
                    "eta_epoch": win_eta,
                    "queue_clearance_s": round(t_clear, 2),
                    "requires_clearance_before_green": needs_clearance,
                    "clearance": {
                        "yellow_s": self.config.yellow_s,
                        "all_red_s": self.config.all_red_s,
                        "pedestrian_clearance_s": self.config.pedestrian_clearance_s,
                    },
                    "compatible_emergencies": compatible,
                    "deferred_emergencies": deferred,
                    "remaining_preemption_budget_s": round(max(0.0, self.config.max_preemption_s - hold_elapsed), 2),
                }
                # Logged when it changes. The same entry every two seconds would push everything else out (FM-3)
                current = (win_app, tuple(compatible), tuple(d["emergency_id"] for d in deferred))
                if self._last_priority.get(jid) == current:
                    continue
                self._last_priority[jid] = current
                self._log_decision(
                    now,
                    "PRIORITY_ASSIGNED",
                    {
                        "junction_id": jid,
                        "winner": winner["emergency_id"],
                        "approach": win_app,
                        "compatible": compatible,
                        "deferred_count": len(deferred),
                    },
                )

        return decisions
