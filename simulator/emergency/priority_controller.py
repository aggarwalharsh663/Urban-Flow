# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Intelligent emergency-vehicle preemption and multi-ambulance conflict resolution."""
from __future__ import annotations
import math
from typing import Callable, Dict, List, Optional
from traffic.vehicle import Vehicle
from traffic.route_manager import INTERSECTIONS, INTERSECTION_HALF, nearest_intersection_ahead
from traffic.collision_system import _approach_from_heading
from signals.traffic_light import IntersectionSignals
from emergency.ambulance import EmergencyEvent


class PriorityController:
    def __init__(self) -> None:
        self.active_events: Dict[str, EmergencyEvent] = {}  # key = vehicle_id
        self.completed_events: List[EmergencyEvent] = []
        self._preempted_ints: Dict[str, str] = {}  # int_id -> winning approach
        self._detected_set: set[str] = set()
        self._entered_set: set[str] = set()

    def reset(self) -> None:
        self.active_events.clear()
        self.completed_events.clear()
        self._preempted_ints.clear()
        self._detected_set.clear()
        self._entered_set.clear()

    def step(
        self,
        sim_time: float,
        vehicles: List[Vehicle],
        intersections: Dict[str, IntersectionSignals],
        approach_queues: Dict[str, Dict[str, int]],
        log_fn: Callable[[str], None],
    ) -> List[dict]:
        """Evaluate approaching emergency vehicles, resolve multi-ambulance conflicts, and preempt signals."""
        # Reset emergency flags
        for v in vehicles:
            v.priority_active = False

        for sig in intersections.values():
            sig.emergency_active = False
            sig.emergency_banner = None

        # Group approaching emergency vehicles by upcoming intersection
        candidates_by_int: Dict[str, List[tuple[Vehicle, str, float]]] = {}
        for v in vehicles:
            if not v.is_emergency or v.completed:
                continue
            iid, dist = nearest_intersection_ahead(v.x, v.z, v.heading)
            if iid is not None and -INTERSECTION_HALF < dist < 95.0:
                app = _approach_from_heading(v.heading)
                candidates_by_int.setdefault(iid, []).append((v, app, dist))

                key = f"{v.id}@{iid}"
                eta = max(0.0, dist / max(v.speed, 6.0))
                if key not in self._detected_set:
                    self._detected_set.add(key)
                    log_fn(f"{v.subtype} ({v.id}) detected from {app} approaching {iid} (ETA {eta:.1f}s)")
                    log_fn(f"Emergency priority requested for {v.id} on {app} approach")
                    self.active_events[v.id] = EmergencyEvent(
                        vehicle_id=v.id,
                        subtype=v.subtype,
                        approach=app,
                        intersection_id=iid,
                        detected_at=sim_time,
                        eta_seconds=eta,
                    )
                else:
                    ev = self.active_events.get(v.id)
                    if ev:
                        ev.eta_seconds = eta
                        ev.intersection_id = iid
                        ev.wait_time = v.wait_time

                if abs(dist) < INTERSECTION_HALF and key not in self._entered_set:
                    self._entered_set.add(key)
                    log_fn(f"{v.subtype} ({v.id}) entered {iid}")

        # Resolve conflicts per intersection
        active_routes: List[dict] = []
        for iid, cands in candidates_by_int.items():
            sig = intersections[iid]
            # Score each candidate: lower ETA + higher queue urgency wins
            def urgency_score(item):
                veh, app, dist = item
                eta = max(0.2, dist / max(veh.speed, 5.0))
                q = approach_queues.get(iid, {}).get(app, 0)
                return eta - 0.25 * q - 0.3 * veh.wait_time

            cands.sort(key=urgency_score)
            winner_v, winner_app, winner_dist = cands[0]
            winner_v.priority_active = True

            prev_app = self._preempted_ints.get(iid)
            if prev_app != winner_app:
                self._preempted_ints[iid] = winner_app
                if len(cands) > 1:
                    other_ids = ", ".join(c[0].id for c in cands[1:])
                    log_fn(f"Multi-emergency conflict at {iid}: {winner_v.id} ({winner_app}) prioritized over {other_ids}")
                log_fn(f"{iid} signal changed -> {winner_app} EMERGENCY GREEN")

            sig.emergency_active = True
            sig.set_approach_emergency_green(winner_app)

            eta = max(0.0, winner_dist / max(winner_v.speed, 6.0))
            sig.remaining = eta
            sig.emergency_banner = {
                "vehicle_id": winner_v.id,
                "subtype": winner_v.subtype,
                "approach": winner_app,
                "eta": round(eta, 1),
                "conflict_count": len(cands),
            }

            active_routes.append({
                "int_id": iid,
                "vehicle_id": winner_v.id,
                "approach": winner_app,
                "eta": round(eta, 1),
                "conflict_count": len(cands),
            })

        # Clear intersections that no longer have emergency vehicles
        cleared_ints = [iid for iid in self._preempted_ints if iid not in candidates_by_int]
        for iid in cleared_ints:
            del self._preempted_ints[iid]
            log_fn(f"Emergency vehicle cleared {iid} — Normal signal cycle restored")

        # Mark completed events
        active_ids = {v.id for cands in candidates_by_int.values() for v, _, _ in cands}
        for vid in list(self.active_events.keys()):
            if vid not in active_ids:
                ev = self.active_events.pop(vid)
                ev.active = False
                ev.cleared_at = sim_time
                ev.time_saved_est = max(6.0, 22.0 - ev.wait_time)
                self.completed_events.append(ev)

        return active_routes
