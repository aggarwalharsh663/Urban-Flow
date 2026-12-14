# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Intelligent adaptive traffic signal controller with exclusive 1-direction-at-a-time phasing."""
from __future__ import annotations
from typing import Dict
from signals.traffic_light import IntersectionSignals

APPROACH_ORDER = ["NORTH", "EAST", "SOUTH", "WEST"]


class AdaptiveController:
    def __init__(self) -> None:
        self.min_green: float = 6.0
        self.max_green: float = 24.0
        self.yellow: float = 2.5
        self.all_red: float = 0.5
        self._state: Dict[str, dict] = {}

    def reset(self) -> None:
        self._state.clear()

    def _ensure(self, iid: str) -> dict:
        if iid not in self._state:
            self._state[iid] = {"dir_idx": 0, "sub": "GREEN", "timer": 0.0, "target_dur": 12.0}
        return self._state[iid]

    def step(
        self,
        dt: float,
        intersections: Dict[str, IntersectionSignals],
        approach_pressure: Dict[str, Dict[str, float]],
    ) -> None:
        for iid, sig in intersections.items():
            if sig.emergency_active or sig.manual_override:
                continue
            st = self._ensure(iid)
            st["timer"] += dt
            app = APPROACH_ORDER[st["dir_idx"] % 4]
            p = approach_pressure.get(iid, {})
            cur_p = p.get(app, 0.0)
            other_p = sum(p.get(d, 0.0) for d in APPROACH_ORDER if d != app)

            if st["sub"] == "GREEN":
                share = cur_p / (cur_p + other_p + 0.1)
                st["target_dur"] = max(self.min_green, min(self.max_green, 7.0 + share * 22.0))
                sig.set_approach_green(app)
                sig.phase_label = f"ADAPTIVE {app} GREEN"
                sig.remaining = max(0.0, st["target_dur"] - st["timer"])
                if (st["timer"] >= self.min_green and cur_p < 0.5 and other_p > 1.0) or st["timer"] >= st["target_dur"]:
                    st["sub"] = "YELLOW"
                    st["timer"] = 0.0

            elif st["sub"] == "YELLOW":
                sig.set_approach_yellow(app)
                sig.phase_label = f"ADAPTIVE {app} YELLOW"
                sig.remaining = max(0.0, self.yellow - st["timer"])
                if st["timer"] >= self.yellow:
                    st["sub"] = "ALL_RED"
                    st["timer"] = 0.0

            elif st["sub"] == "ALL_RED":
                sig.set_all_red()
                sig.phase_label = "ALL RED CLEARANCE"
                sig.remaining = max(0.0, self.all_red - st["timer"])
                if st["timer"] >= self.all_red:
                    st["dir_idx"] = (st["dir_idx"] + 1) % 4
                    st["sub"] = "GREEN"
                    st["timer"] = 0.0

    def to_dict(self) -> dict:
        return {"min_green": self.min_green, "max_green": self.max_green, "yellow": self.yellow}
