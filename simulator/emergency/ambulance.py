# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Emergency vehicle tracking and response metrics."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional


@dataclass
class EmergencyEvent:
    vehicle_id: str
    subtype: str
    approach: str
    intersection_id: str
    detected_at: float
    eta_seconds: float
    wait_time: float = 0.0
    cleared_at: Optional[float] = None
    time_saved_est: float = 0.0
    vehicles_stopped: int = 0
    transition_time: float = 1.2
    active: bool = True

    def to_dict(self) -> dict:
        return {
            "vehicle_id": self.vehicle_id,
            "subtype": self.subtype,
            "approach": self.approach,
            "intersection_id": self.intersection_id,
            "eta": round(self.eta_seconds, 1),
            "wait_time": round(self.wait_time, 1),
            "time_saved": round(self.time_saved_est, 1),
            "vehicles_stopped": self.vehicles_stopped,
            "transition_time": round(self.transition_time, 1),
            "active": self.active,
        }
