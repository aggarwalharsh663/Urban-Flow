"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Original Author & Sole Intellectual Property Owner: Urban Flow
Any additions, modifications, or contributed files to this project automatically
and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Unified Corridor Runtime:
Combines the 4 genuine control modes (fixed, independent_adaptive, coordinated,
coordinated_emergency) with CorridorCoordinator, EmergencyCorridorCoordinator,
and AmbulanceDetector using only real backend/simulator observations.
"""
from __future__ import annotations

import copy
import threading
import time
from typing import Dict, List, Optional

try:
    from services.ambulance_detector import AmbulanceDetector
    from services.corridor_coordinator import (
        CoordinatorConfig,
        CorridorCoordinator,
        _fallback_adaptive_plan,
    )
    from services.emergency_corridor import (
        EmergencyCorridorConfig,
        EmergencyCorridorCoordinator,
    )
except ImportError:
    from backend.services.ambulance_detector import AmbulanceDetector
    from backend.services.corridor_coordinator import (
        CoordinatorConfig,
        CorridorCoordinator,
        _fallback_adaptive_plan,
    )
    from backend.services.emergency_corridor import (
        EmergencyCorridorConfig,
        EmergencyCorridorCoordinator,
    )

VALID_CONTROL_MODES = (
    "fixed",
    "independent_adaptive",
    "coordinated",
    "coordinated_emergency",
)


class CorridorRuntime:
    """Thread-safe runtime orchestrating coordination, emergency priority, and control modes."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.control_mode: str = "coordinated_emergency"
        self.scenario: str = "normal_city"
        self.coordinator = CorridorCoordinator(CoordinatorConfig())
        self.emergency_coord = EmergencyCorridorCoordinator(EmergencyCorridorConfig())
        self.ambulance_detector = AmbulanceDetector()
        self._last_decisions: Dict[str, dict] = {}
        self._last_emergency_decisions: Dict[str, dict] = {}
        self._last_result: dict = {}

    def set_control_mode(self, mode: str) -> str:
        m = str(mode or "").strip().lower()
        if m not in VALID_CONTROL_MODES:
            raise ValueError(f"Unsupported control_mode {mode!r}. Must be one of {VALID_CONTROL_MODES}.")
        with self._lock:
            self.control_mode = m
            return self.control_mode

    def set_scenario(self, scenario: str) -> None:
        with self._lock:
            self.scenario = scenario

    def snapshot(self) -> dict:
        """The last decisions, without deciding anything new. Safe for requests that must not change anything (FM-3)."""
        with self._lock:
            result = copy.deepcopy(self._last_result) if self._last_result else self.evaluate({})
            result.update(control_mode=self.control_mode, scenario=self.scenario, emergency_history=list(self.emergency_coord.decision_log[-25:]))
            return result

    def evaluate(
        self,
        observations_by_junction: Dict[str, dict],
        sim_signals: Optional[Dict[str, dict]] = None,
        now_epoch: Optional[float] = None,
    ) -> dict:
        """
        Evaluate real observations under the active control_mode.
        Never fabricates counts if observations_by_junction is empty.
        """
        now = time.time() if now_epoch is None else float(now_epoch)
        with self._lock:
            if not observations_by_junction:
                self._last_result = {
                    "control_mode": self.control_mode,
                    "scenario": self.scenario,
                    "has_live_observations": False,
                    "coordination_decisions": {},
                    "emergency_decisions": {},
                    "platoons": [],
                    "emergency_history": list(self.emergency_coord.decision_log[-25:]),
                    "ambulance_detector": self.ambulance_detector.get_model_status(),
                }
                return self._last_result

            jstates_for_eval: Dict[str, dict] = {}
            for jid, bundle in observations_by_junction.items():
                if jid not in self.coordinator.config.corridor_order:
                    continue
                approaches = bundle.get("approaches", {})
                counts = {a: int(approaches.get(a, {}).get("vehicle_count", 0)) for a in ("NORTH", "SOUTH", "EAST", "WEST")}
                queues = {a: int(approaches.get(a, {}).get("queue_length", 0)) for a in ("NORTH", "SOUTH", "EAST", "WEST")}
                sig_info = (sim_signals or {}).get(jid, {})
                phase_str = str(sig_info.get("phase", "NORTH GREEN")).upper()
                active_app = "NORTH"
                for cand in ("NORTH", "SOUTH", "EAST", "WEST"):
                    if cand in phase_str:
                        active_app = cand
                        break
                active_color = "YELLOW" if "YELLOW" in phase_str else ("RED" if "ALL RED" in phase_str else "GREEN")
                jstate = {
                    "junction_id": jid,
                    "timestamp": bundle.get("timestamp", now),
                    "vehicle_counts_by_approach": counts,
                    "queue_lengths_by_approach": queues,
                    "active_approach": active_app,
                    "active_color": active_color,
                    "current_green_duration": float(sig_info.get("remaining", 12.0)),
                    "remaining_phase_time": float(sig_info.get("remaining", 0.0)),
                    "emergency_active": bool(sig_info.get("emergency", False)),
                }
                jstates_for_eval[jid] = jstate
                try:
                    self.coordinator.ingest_junction_state(jstate, now_epoch=now)
                except ValueError:
                    pass

            coord_decisions: Dict[str, dict] = {}
            emg_decisions: Dict[str, dict] = {}

            if self.control_mode == "fixed":
                for jid in jstates_for_eval:
                    coord_decisions[jid] = {
                        "junction_id": jid,
                        "mode": "FIXED_CYCLE",
                        "approved": True,
                        "reason": "Fixed-time per-junction signal schedule active.",
                        "proposal": None,
                    }
            elif self.control_mode == "independent_adaptive":
                for jid, js in jstates_for_eval.items():
                    plan = _fallback_adaptive_plan(js["vehicle_counts_by_approach"], 120)
                    coord_decisions[jid] = {
                        "junction_id": jid,
                        "mode": "INDEPENDENT_ADAPTIVE",
                        "approved": True,
                        "reason": "Independent junction adaptive plan (no inter-junction coordination).",
                        "fallback_plan": plan,
                        "proposal": None,
                    }
            else:
                coord_decisions = self.coordinator.evaluate_corridor(now_epoch=now, cycle_id=int(now // 60))
                if self.control_mode == "coordinated_emergency":
                    emg_decisions = self.emergency_coord.evaluate_priority(jstates_for_eval, now_epoch=now)

            self._last_decisions = coord_decisions
            self._last_emergency_decisions = emg_decisions
            self._last_result = {
                "control_mode": self.control_mode,
                "scenario": self.scenario,
                "has_live_observations": True,
                "coordination_decisions": coord_decisions,
                "emergency_decisions": emg_decisions,
                "platoons": list(self.coordinator._platoons[-15:]),
                "emergency_history": list(self.emergency_coord.decision_log[-25:]),
                "ambulance_detector": self.ambulance_detector.get_model_status(),
            }
            return self._last_result

    def trigger_simulated_emergency(
        self,
        *,
        source_junction: str = "INT_A",
        destination_route: Optional[List[str]] = None,
        approach: str = "NORTH",
        eta_seconds: float = 6.0,
    ) -> dict:
        route = destination_route or ["INT_A", "INT_B", "INT_C"]
        ev = self.ambulance_detector.create_simulated_emergency_event(
            source_junction=source_junction,
            destination_route=route,
            approach=approach,
            eta_seconds=eta_seconds,
        )
        reg = self.emergency_coord.receive_emergency_event(ev)
        return {"event": ev, "registration": reg}
