# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Coordinated Green-Wave corridor signal controller across Intersections A -> B -> C -> D."""
from __future__ import annotations
from typing import Dict
from signals.traffic_light import IntersectionSignals
from traffic.route_manager import CORRIDOR_ORDER


class CoordinatedController:
    def __init__(self) -> None:
        self.cycle_length: float = 54.0
        self.green_duration: float = 28.0
        self.yellow_duration: float = 4.0
        self.offset_seconds: float = 8.5  # ~120m / 14 m/s = 8.5s green wave offset
        self.phase_sequence: str = "NS_FIRST"  # NS_FIRST or EW_FIRST
        self._clock: float = 0.0

    def reset(self) -> None:
        self._clock = 0.0

    def configure(
        self,
        offset: float = 8.5,
        cycle_length: float = 54.0,
        green_duration: float = 28.0,
        yellow_duration: float = 4.0,
        phase_sequence: str = "NS_FIRST",
    ) -> None:
        self.offset_seconds = max(0.0, float(offset))
        self.cycle_length = max(20.0, float(cycle_length))
        self.yellow_duration = max(2.0, float(yellow_duration))
        self.green_duration = max(8.0, min(self.cycle_length - 2 * self.yellow_duration - 6.0, float(green_duration)))
        self.phase_sequence = phase_sequence

    def step(self, dt: float, intersections: Dict[str, IntersectionSignals]) -> None:
        self._clock += dt
        slot = self.cycle_length / 4.0
        g_dur = max(4.0, slot - self.yellow_duration - 1.5)
        order = ["NORTH", "EAST", "SOUTH", "WEST"]

        for idx, iid in enumerate(CORRIDOR_ORDER):
            sig = intersections.get(iid)
            if not sig or sig.emergency_active or sig.manual_override:
                continue

            local_t = (self._clock - idx * self.offset_seconds) % self.cycle_length
            dir_idx = int(local_t // slot) % 4
            app = order[dir_idx]
            in_slot = local_t % slot

            if in_slot < g_dur:
                sig.set_approach_green(app)
                sig.remaining = g_dur - in_slot
                sig.phase_label = f"GREEN WAVE {app} (Off {idx * self.offset_seconds:.1f}s)"
            elif in_slot < g_dur + self.yellow_duration:
                sig.set_approach_yellow(app)
                sig.remaining = (g_dur + self.yellow_duration) - in_slot
                sig.phase_label = f"GREEN WAVE {app} YELLOW"
            else:
                sig.set_all_red()
                sig.remaining = slot - in_slot
                sig.phase_label = "ALL RED CLEARANCE"

    def to_dict(self) -> dict:
        return {
            "offset": self.offset_seconds,
            "cycle_length": self.cycle_length,
            "green_duration": self.green_duration,
            "yellow_duration": self.yellow_duration,
            "phase_sequence": self.phase_sequence,
        }
