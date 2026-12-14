# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Fixed-time traffic signal controller with independent per-junction controllers."""
from __future__ import annotations
from typing import Dict, Iterable, List, Optional, Tuple
from signals.traffic_light import IntersectionSignals


class JunctionFixedController:
    """Independent fixed-time signal controller for a single junction."""

    def __init__(
        self,
        int_id: str,
        ns_green: float = 12.0,
        ew_green: float = 12.0,
        yellow: float = 2.5,
        all_red: float = 0.5,
        phase_idx: int = 0,
        timer: float = 0.0,
    ) -> None:
        self.int_id = int_id
        self.ns_green = max(5.0, float(ns_green))
        self.ew_green = max(5.0, float(ew_green))
        self.yellow = max(2.0, float(yellow))
        self.all_red = max(0.2, float(all_red))
        self.use_left_phase: bool = False
        self._phase_idx: int = int(phase_idx) % 12
        self._timer: float = max(0.0, float(timer))

    def _phases(self) -> List[Tuple[str, float]]:
        # Exclusive 1-direction-at-a-time phasing so vehicles never enter from multiple directions simultaneously
        return [
            ("NORTH_GREEN", self.ns_green),
            ("NORTH_YELLOW", self.yellow),
            ("ALL_RED", self.all_red),
            ("EAST_GREEN", self.ew_green),
            ("EAST_YELLOW", self.yellow),
            ("ALL_RED", self.all_red),
            ("SOUTH_GREEN", self.ns_green),
            ("SOUTH_YELLOW", self.yellow),
            ("ALL_RED", self.all_red),
            ("WEST_GREEN", self.ew_green),
            ("WEST_YELLOW", self.yellow),
            ("ALL_RED", self.all_red),
        ]

    def reset(self, phase_idx: int = 0, timer: float = 0.0) -> None:
        self._phase_idx = int(phase_idx) % 12
        self._timer = max(0.0, float(timer))

    def configure(
        self,
        ns_green: float = 12.0,
        ew_green: float = 12.0,
        yellow: float = 3.0,
        use_left_phase: bool = False,
    ) -> None:
        self.ns_green = max(5.0, float(ns_green))
        self.ew_green = max(5.0, float(ew_green))
        self.yellow = max(2.0, float(yellow))
        self.use_left_phase = bool(use_left_phase)

    def step(self, dt: float, sig: IntersectionSignals) -> None:
        phases = self._phases()
        self._timer += dt
        name, dur = phases[self._phase_idx % len(phases)]
        if self._timer >= dur:
            self._timer -= dur
            self._phase_idx = (self._phase_idx + 1) % len(phases)
            name, dur = phases[self._phase_idx]

        if sig.emergency_active or sig.manual_override:
            return

        rem = max(0.0, dur - self._timer)
        sig.remaining = rem
        if name == "ALL_RED":
            sig.set_all_red()
            sig.phase_label = "ALL RED CLEARANCE"
        elif name.endswith("_GREEN"):
            sig.set_approach_green(name.split("_")[0])
        elif name.endswith("_YELLOW"):
            sig.set_approach_yellow(name.split("_")[0])

    def to_dict(self) -> dict:
        phases = self._phases()
        name, dur = phases[self._phase_idx % len(phases)]
        return {
            "int_id": self.int_id,
            "ns_green": self.ns_green,
            "ew_green": self.ew_green,
            "yellow": self.yellow,
            "phase_idx": self._phase_idx,
            "phase": name,
            "remaining": round(max(0.0, dur - self._timer), 2),
        }


class FixedController:
    """Manages independent JunctionFixedController instances for each junction in the corridor."""

    def __init__(self) -> None:
        self.ns_green: float = 12.0
        self.ew_green: float = 12.0
        self.yellow: float = 2.5
        self.all_red: float = 0.5
        self.left_green: float = 7.0
        self.use_left_phase: bool = False
        self.controllers: Dict[str, JunctionFixedController] = {}

    def _ensure_controller(self, iid: str, idx: int = 0) -> JunctionFixedController:
        if iid not in self.controllers:
            # Independent default phase per junction (0, 3, 6, 9) so junctions don't mirror each other
            self.controllers[iid] = JunctionFixedController(
                iid,
                ns_green=self.ns_green,
                ew_green=self.ew_green,
                yellow=self.yellow,
                all_red=self.all_red,
                phase_idx=(idx * 3) % 12,
                timer=0.0,
            )
        return self.controllers[iid]

    @property
    def _phase_idx(self) -> int:
        ctrl = self.controllers.get("INT_B") or next(iter(self.controllers.values()), None)
        return ctrl._phase_idx if ctrl else 0

    @_phase_idx.setter
    def _phase_idx(self, value: int) -> None:
        ctrl = self._ensure_controller("INT_B", 1)
        ctrl._phase_idx = int(value) % 12

    @property
    def _timer(self) -> float:
        ctrl = self.controllers.get("INT_B") or next(iter(self.controllers.values()), None)
        return ctrl._timer if ctrl else 0.0

    @_timer.setter
    def _timer(self, value: float) -> None:
        ctrl = self._ensure_controller("INT_B", 1)
        ctrl._timer = max(0.0, float(value))

    def reset(self, intersection_ids: Optional[Iterable[str]] = None) -> None:
        if intersection_ids is not None:
            ids = list(intersection_ids)
            self.controllers = {
                iid: JunctionFixedController(
                    iid,
                    ns_green=self.ns_green,
                    ew_green=self.ew_green,
                    yellow=self.yellow,
                    all_red=self.all_red,
                    phase_idx=(idx * 3) % 12,
                    timer=0.0,
                )
                for idx, iid in enumerate(ids)
            }
        else:
            for idx, (iid, ctrl) in enumerate(self.controllers.items()):
                ctrl.reset(phase_idx=(idx * 3) % 12, timer=0.0)

    def set_junction_phase(self, int_id: str, phase_idx: int, timer: float = 0.0) -> None:
        ctrl = self._ensure_controller(int_id)
        ctrl.reset(phase_idx=phase_idx, timer=timer)

    def configure(
        self,
        ns_green: float = 12.0,
        ew_green: float = 12.0,
        yellow: float = 3.0,
        use_left_phase: bool = False,
        int_id: Optional[str] = None,
    ) -> None:
        if int_id and int_id in self.controllers:
            self.controllers[int_id].configure(ns_green, ew_green, yellow, use_left_phase)
            return
        self.ns_green = max(5.0, float(ns_green))
        self.ew_green = max(5.0, float(ew_green))
        self.yellow = max(2.0, float(yellow))
        self.use_left_phase = bool(use_left_phase)
        for ctrl in self.controllers.values():
            ctrl.configure(ns_green, ew_green, yellow, use_left_phase)

    def step(self, dt: float, intersections: Dict[str, IntersectionSignals]) -> None:
        for idx, (iid, sig) in enumerate(intersections.items()):
            ctrl = self._ensure_controller(iid, idx)
            ctrl.step(dt, sig)

    def to_dict(self) -> dict:
        return {
            "ns_green": self.ns_green,
            "ew_green": self.ew_green,
            "yellow": self.yellow,
            "use_left_phase": self.use_left_phase,
            "per_junction": {iid: ctrl.to_dict() for iid, ctrl in self.controllers.items()},
        }
