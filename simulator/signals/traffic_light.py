# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Traffic light state machine, 12-movement model, and conflict prevention."""
from __future__ import annotations
from typing import Dict, List, Optional, Tuple

MOVEMENTS = [
    "NORTH_THRU", "NORTH_LEFT", "NORTH_RIGHT",
    "SOUTH_THRU", "SOUTH_LEFT", "SOUTH_RIGHT",
    "EAST_THRU",  "EAST_LEFT",  "EAST_RIGHT",
    "WEST_THRU",  "WEST_LEFT",  "WEST_RIGHT",
]

# Compatible movement groups for RHD (drive on left: LEFT is curbside, RIGHT crosses oncoming)
CONFLICTS: Dict[str, set[str]] = {
    "NORTH_THRU":  {"EAST_THRU", "EAST_RIGHT", "EAST_LEFT", "WEST_THRU", "WEST_RIGHT", "SOUTH_RIGHT"},
    "SOUTH_THRU":  {"EAST_THRU", "EAST_RIGHT", "WEST_THRU", "WEST_RIGHT", "WEST_LEFT", "NORTH_RIGHT"},
    "NORTH_RIGHT": {"SOUTH_THRU", "EAST_THRU", "EAST_RIGHT", "WEST_THRU", "WEST_RIGHT"},
    "SOUTH_RIGHT": {"NORTH_THRU", "EAST_THRU", "EAST_RIGHT", "WEST_THRU", "WEST_RIGHT"},
    "NORTH_LEFT":  {"WEST_THRU", "SOUTH_RIGHT"},
    "SOUTH_LEFT":  {"EAST_THRU", "NORTH_RIGHT"},
    "EAST_THRU":   {"NORTH_THRU", "NORTH_RIGHT", "SOUTH_THRU", "SOUTH_RIGHT", "SOUTH_LEFT", "WEST_RIGHT"},
    "WEST_THRU":   {"NORTH_THRU", "NORTH_RIGHT", "NORTH_LEFT", "SOUTH_THRU", "SOUTH_RIGHT", "EAST_RIGHT"},
    "EAST_RIGHT":  {"WEST_THRU", "NORTH_THRU", "NORTH_RIGHT", "SOUTH_THRU", "SOUTH_RIGHT"},
    "WEST_RIGHT":  {"EAST_THRU", "NORTH_THRU", "NORTH_RIGHT", "SOUTH_THRU", "SOUTH_RIGHT"},
    "EAST_LEFT":   {"NORTH_THRU", "WEST_RIGHT"},
    "WEST_LEFT":   {"SOUTH_THRU", "EAST_RIGHT"},
}


class IntersectionSignals:
    """Manages all 12 movement signals for one intersection with strict conflict prevention."""

    def __init__(self, int_id: str) -> None:
        self.int_id = int_id
        self.states: Dict[str, str] = {m: "RED" for m in MOVEMENTS}
        self.phase_label: str = "NORTH-SOUTH GREEN"
        self.remaining: float = 30.0
        self.emergency_active: bool = False
        self.emergency_banner: Optional[dict] = None
        self.manual_override: bool = False
        self.set_approach_green("NORTH")

    def set_all_red(self) -> None:
        for m in MOVEMENTS:
            self.states[m] = "RED"

    def set_ns_green(self) -> None:
        self.set_all_red()
        for m in ("NORTH_THRU", "NORTH_LEFT", "SOUTH_THRU", "SOUTH_LEFT"):
            self.states[m] = "GREEN"
        self.phase_label = "NORTH-SOUTH GREEN"

    def set_ns_yellow(self) -> None:
        for m in ("NORTH_THRU", "NORTH_LEFT", "SOUTH_THRU", "SOUTH_LEFT", "NORTH_RIGHT", "SOUTH_RIGHT"):
            if self.states[m] == "GREEN":
                self.states[m] = "YELLOW"
        self.phase_label = "NORTH-SOUTH YELLOW"

    def set_ew_green(self) -> None:
        self.set_all_red()
        for m in ("EAST_THRU", "EAST_LEFT", "WEST_THRU", "WEST_LEFT"):
            self.states[m] = "GREEN"
        self.phase_label = "EAST-WEST GREEN"

    def set_ew_yellow(self) -> None:
        for m in ("EAST_THRU", "EAST_LEFT", "WEST_THRU", "WEST_LEFT", "EAST_RIGHT", "WEST_RIGHT"):
            if self.states[m] == "GREEN":
                self.states[m] = "YELLOW"
        self.phase_label = "EAST-WEST YELLOW"

    def set_ns_left_green(self) -> None:
        self.set_all_red()
        for m in ("NORTH_RIGHT", "SOUTH_RIGHT", "NORTH_LEFT", "SOUTH_LEFT"):
            self.states[m] = "GREEN"
        self.phase_label = "N-S PROTECTED RIGHT"

    def set_ew_left_green(self) -> None:
        self.set_all_red()
        for m in ("EAST_RIGHT", "WEST_RIGHT", "EAST_LEFT", "WEST_LEFT"):
            self.states[m] = "GREEN"
        self.phase_label = "E-W PROTECTED RIGHT"

    def set_approach_green(self, approach: str) -> None:
        """Give exclusive GREEN to a single approach (THRU, LEFT, RIGHT) while all others are RED."""
        self.set_all_red()
        for suffix in ("THRU", "LEFT", "RIGHT"):
            self.states[f"{approach}_{suffix}"] = "GREEN"
        self.phase_label = f"{approach} GREEN"

    def set_approach_yellow(self, approach: str) -> None:
        for suffix in ("THRU", "LEFT", "RIGHT"):
            if self.states[f"{approach}_{suffix}"] == "GREEN":
                self.states[f"{approach}_{suffix}"] = "YELLOW"
        self.phase_label = f"{approach} YELLOW"

    def set_approach_emergency_green(self, approach: str) -> None:
        self.set_all_red()
        for suffix in ("THRU", "LEFT", "RIGHT"):
            self.states[f"{approach}_{suffix}"] = "GREEN"
        self.phase_label = f"EMERGENCY: {approach}"

    def try_set_movement(self, movement: str, color: str) -> Tuple[bool, str]:
        """Manual control with strict conflict prevention."""
        if movement not in self.states:
            return False, f"Unknown movement {movement}"
        color = color.upper()
        if color not in ("RED", "YELLOW", "GREEN"):
            return False, f"Invalid color {color}"
        if color in ("GREEN", "YELLOW"):
            conflicts = [
                c for c in CONFLICTS.get(movement, set())
                if self.states.get(c) in ("GREEN", "YELLOW")
            ]
            if conflicts:
                return False, f"Conflict blocked: {movement} conflicts with {', '.join(sorted(conflicts))}"
        self.states[movement] = color
        self.manual_override = True
        self.phase_label = "MANUAL CONTROL"
        return True, f"{movement} set to {color}"

    def to_dict(self) -> dict:
        return {
            "id": self.int_id,
            "states": dict(self.states),
            "phase": self.phase_label,
            "remaining": round(max(0.0, self.remaining), 1),
            "emergency": self.emergency_active,
            "emergency_banner": self.emergency_banner,
            "manual": self.manual_override,
        }
