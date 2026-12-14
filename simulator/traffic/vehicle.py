# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Vehicle models, classes, subtypes, and state tracking."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Tuple, Optional
import random


class VehicleClass(str, Enum):
    CAR = "CAR"
    BIKE = "BIKE"
    BUS = "BUS"
    TRUCK = "TRUCK"
    EMERGENCY = "EMERGENCY"


class TurnIntent(str, Enum):
    STRAIGHT = "STRAIGHT"
    LEFT = "LEFT"
    RIGHT = "RIGHT"


VEHICLE_SPECS = {
    "Sedan":        {"cls": VehicleClass.CAR,       "len": 4.4, "wid": 1.85, "hei": 1.45, "speed": 15.0, "accel": 2.8, "decel": 4.5, "prefix": "CAR",   "colors": ["#e63946", "#457b9d", "#2a9d8f", "#f4a261", "#e9c46a", "#a8dadc", "#f1faee", "#6c757d"]},
    "Hatchback":    {"cls": VehicleClass.CAR,       "len": 3.9, "wid": 1.78, "hei": 1.42, "speed": 14.5, "accel": 2.9, "decel": 4.6, "prefix": "CAR",   "colors": ["#3a86ff", "#ff006e", "#8338ec", "#fb5607", "#ffbe0b", "#ffffff"]},
    "SUV":          {"cls": VehicleClass.CAR,       "len": 4.8, "wid": 2.00, "hei": 1.75, "speed": 14.2, "accel": 2.5, "decel": 4.2, "prefix": "CAR",   "colors": ["#1d3557", "#2b2d42", "#4a4e69", "#8d99ae", "#264653", "#d90429"]},
    "Taxi":         {"cls": VehicleClass.CAR,       "len": 4.4, "wid": 1.85, "hei": 1.50, "speed": 15.5, "accel": 3.0, "decel": 4.5, "prefix": "CAR",   "colors": ["#ffb703"]},
    "Motorcycle":   {"cls": VehicleClass.BIKE,      "len": 2.1, "wid": 0.85, "hei": 1.15, "speed": 17.5, "accel": 4.0, "decel": 5.5, "prefix": "BIKE",  "colors": ["#d90429", "#111111", "#0077b6", "#fb8500"]},
    "Scooter":      {"cls": VehicleClass.BIKE,      "len": 1.8, "wid": 0.78, "hei": 1.10, "speed": 13.5, "accel": 3.2, "decel": 5.0, "prefix": "BIKE",  "colors": ["#00b4d8", "#f72585", "#7209b7", "#ffffff"]},
    "Sports Bike":  {"cls": VehicleClass.BIKE,      "len": 2.2, "wid": 0.85, "hei": 1.12, "speed": 19.5, "accel": 4.6, "decel": 6.0, "prefix": "BIKE",  "colors": ["#ff0000", "#00ff88", "#ffcc00", "#1e90ff"]},
    "Truck":        {"cls": VehicleClass.TRUCK,     "len": 7.6, "wid": 2.45, "hei": 3.10, "speed": 11.5, "accel": 1.4, "decel": 3.2, "prefix": "TRUCK", "colors": ["#495057", "#343a40", "#6c757d", "#8d5524", "#2b4c7e"]},
    "Trailer":      {"cls": VehicleClass.TRUCK,     "len": 9.8, "wid": 2.50, "hei": 3.40, "speed": 10.5, "accel": 1.1, "decel": 2.8, "prefix": "TRUCK", "colors": ["#b5651d", "#3d5a80", "#5c6b73", "#a4161a"]},
    "Delivery Truck":{"cls": VehicleClass.TRUCK,    "len": 6.4, "wid": 2.30, "hei": 2.80, "speed": 12.2, "accel": 1.7, "decel": 3.5, "prefix": "TRUCK", "colors": ["#f8f9fa", "#ffd166", "#118ab2"]},
    "City Bus":     {"cls": VehicleClass.BUS,       "len": 9.5, "wid": 2.50, "hei": 3.05, "speed": 11.8, "accel": 1.5, "decel": 3.3, "prefix": "BUS",   "colors": ["#0077b6", "#0096c7", "#2a9d8f"]},
    "School Bus":   {"cls": VehicleClass.BUS,       "len": 8.8, "wid": 2.45, "hei": 2.95, "speed": 11.5, "accel": 1.4, "decel": 3.3, "prefix": "BUS",   "colors": ["#ffb703"]},
    "Ambulance":    {"cls": VehicleClass.EMERGENCY, "len": 5.6, "wid": 2.15, "hei": 2.45, "speed": 21.0, "accel": 3.8, "decel": 5.5, "prefix": "AMB",   "colors": ["#ffffff"]},
    "Fire Truck":   {"cls": VehicleClass.EMERGENCY, "len": 8.6, "wid": 2.45, "hei": 3.05, "speed": 18.0, "accel": 2.6, "decel": 4.4, "prefix": "FIRE",  "colors": ["#d90429"]},
    "Police":       {"cls": VehicleClass.EMERGENCY, "len": 4.6, "wid": 1.90, "hei": 1.50, "speed": 22.0, "accel": 4.2, "decel": 5.8, "prefix": "POL",   "colors": ["#111827"]},
}

CLASS_SUBTYPES = {
    VehicleClass.CAR: ["Sedan", "Hatchback", "SUV", "Taxi"],
    VehicleClass.BIKE: ["Motorcycle", "Scooter", "Sports Bike"],
    VehicleClass.TRUCK: ["Truck", "Trailer", "Delivery Truck"],
    VehicleClass.BUS: ["City Bus", "School Bus"],
    VehicleClass.EMERGENCY: ["Ambulance", "Fire Truck", "Police"],
}


@dataclass
class Vehicle:
    id: str
    vclass: VehicleClass
    subtype: str
    approach: str          # NORTH, SOUTH, EAST, WEST
    turn_intent: TurnIntent
    lane: int              # 0=inner(left), 1=mid(straight), 2=outer(straight/right)
    x: float
    z: float
    heading: float         # radians, 0 = +Z, pi = -Z, pi/2 = +X, -pi/2 = -X
    waypoints: List[Tuple[float, float]] = field(default_factory=list)
    waypoint_idx: int = 0
    speed: float = 0.0
    max_speed: float = 14.0
    length: float = 4.4
    width: float = 1.85
    height: float = 1.45
    max_accel: float = 2.6
    comfort_decel: float = 4.2
    color: str = "#e63946"
    is_emergency: bool = False
    priority_active: bool = False

    # Driver randomness & behavior
    aggression: float = 1.0
    braking: bool = False
    status: str = "MOVING"
    current_intersection: Optional[str] = None
    in_intersection: bool = False

    # Metrics
    spawn_time: float = 0.0
    wait_time: float = 0.0
    travel_time: float = 0.0
    ideal_travel_time: float = 0.0
    stops: int = 0
    was_stopped: bool = False
    passed_intersections: set = field(default_factory=set)
    lane_change_cooldown: float = 0.0
    completed: bool = False

    @classmethod
    def create(
        cls,
        vid: str,
        subtype: str,
        approach: str,
        turn_intent: TurnIntent,
        lane: int,
        waypoints: List[Tuple[float, float]],
        spawn_time: float,
    ) -> "Vehicle":
        spec = VEHICLE_SPECS[subtype]
        agg = random.uniform(0.88, 1.14)
        x0, z0 = waypoints[0]
        x1, z1 = waypoints[1] if len(waypoints) > 1 else (x0, z0 + 1.0)
        import math
        heading = math.atan2(x1 - x0, z1 - z0)
        total_dist = sum(
            math.hypot(waypoints[i + 1][0] - waypoints[i][0], waypoints[i + 1][1] - waypoints[i][1])
            for i in range(len(waypoints) - 1)
        )
        max_spd = spec["speed"] * agg
        return cls(
            id=vid,
            vclass=spec["cls"],
            subtype=subtype,
            approach=approach,
            turn_intent=turn_intent,
            lane=lane,
            x=x0,
            z=z0,
            heading=heading,
            waypoints=waypoints,
            waypoint_idx=1,
            speed=max_spd * 0.65,
            max_speed=max_spd,
            length=spec["len"],
            width=spec["wid"],
            height=spec["hei"],
            max_accel=spec["accel"] * agg,
            comfort_decel=spec["decel"],
            color=random.choice(spec["colors"]),
            is_emergency=(spec["cls"] == VehicleClass.EMERGENCY),
            aggression=agg,
            spawn_time=spawn_time,
            ideal_travel_time=total_dist / max(max_spd, 1.0),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "vclass": self.vclass.value,
            "subtype": self.subtype,
            "approach": self.approach,
            "turn": self.turn_intent.value,
            "lane": self.lane,
            "x": round(self.x, 2),
            "z": round(self.z, 2),
            "h": round(self.heading, 3),
            "spd": round(self.speed * 3.6, 1),  # km/h
            "len": self.length,
            "wid": self.width,
            "hei": self.height,
            "col": self.color,
            "emg": self.is_emergency,
            "pri": self.priority_active,
            "brk": self.braking,
            "st": self.status,
            "wt": round(self.wait_time, 1),
            "stops": self.stops,
        }
