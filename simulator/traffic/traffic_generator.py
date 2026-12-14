# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Per-direction traffic demand generator and density presets."""
from __future__ import annotations
import math
import random
from typing import Dict
from traffic.vehicle import VehicleClass, CLASS_SUBTYPES, TurnIntent

DENSITY_PRESETS: Dict[str, Dict[str, Dict[str, float]]] = {
    "low": {
        "NORTH": {"CAR": 10, "BIKE": 5, "BUS": 1, "TRUCK": 2, "EMERGENCY": 0},
        "SOUTH": {"CAR": 10, "BIKE": 5, "BUS": 1, "TRUCK": 2, "EMERGENCY": 0},
        "EAST":  {"CAR": 8,  "BIKE": 4, "BUS": 1, "TRUCK": 2, "EMERGENCY": 0},
        "WEST":  {"CAR": 8,  "BIKE": 4, "BUS": 1, "TRUCK": 2, "EMERGENCY": 0},
    },
    "normal": {
        "NORTH": {"CAR": 60, "BIKE": 30, "BUS": 6, "TRUCK": 10, "EMERGENCY": 1.5},
        "SOUTH": {"CAR": 60, "BIKE": 30, "BUS": 6, "TRUCK": 10, "EMERGENCY": 1.5},
        "EAST":  {"CAR": 50, "BIKE": 25, "BUS": 5, "TRUCK": 8,  "EMERGENCY": 1.0},
        "WEST":  {"CAR": 50, "BIKE": 25, "BUS": 5, "TRUCK": 8,  "EMERGENCY": 1.0},
    },
    "heavy": {
        "NORTH": {"CAR": 65, "BIKE": 32, "BUS": 6, "TRUCK": 12, "EMERGENCY": 1},
        "SOUTH": {"CAR": 60, "BIKE": 30, "BUS": 5, "TRUCK": 10, "EMERGENCY": 1},
        "EAST":  {"CAR": 55, "BIKE": 25, "BUS": 5, "TRUCK": 10, "EMERGENCY": 1},
        "WEST":  {"CAR": 55, "BIKE": 25, "BUS": 5, "TRUCK": 10, "EMERGENCY": 1},
    },
    "extreme": {
        "NORTH": {"CAR": 105, "BIKE": 50, "BUS": 10, "TRUCK": 18, "EMERGENCY": 2},
        "SOUTH": {"CAR": 105, "BIKE": 50, "BUS": 10, "TRUCK": 18, "EMERGENCY": 2},
        "EAST":  {"CAR": 95,  "BIKE": 45, "BUS": 8,  "TRUCK": 16, "EMERGENCY": 2},
        "WEST":  {"CAR": 95,  "BIKE": 45, "BUS": 8,  "TRUCK": 16, "EMERGENCY": 2},
    },
}


class TrafficGenerator:
    """Generates vehicles per direction & class according to vehicles/minute rates (supports per-junction volumes)."""

    def __init__(self) -> None:
        self.preset: str = "normal"
        self.rates: Dict[str, Dict[str, float]] = {
            d: dict(vals) for d, vals in DENSITY_PRESETS["normal"].items()
        }
        self.junction_rates: Dict[str, Dict[str, Dict[str, float]]] = {}
        self._accum: Dict[str, Dict[str, float]] = {
            d: {c: random.uniform(0.0, 0.5) for c in vals}
            for d, vals in self.rates.items()
        }
        self._j_accum: Dict[str, Dict[str, Dict[str, float]]] = {}
        self.enabled: bool = True

    def apply_preset(self, preset_name: str) -> None:
        key = preset_name.lower()
        if key in DENSITY_PRESETS:
            self.preset = key
            self.rates = {d: dict(vals) for d, vals in DENSITY_PRESETS[key].items()}
            self.junction_rates.clear()
            self._j_accum.clear()

    def set_rates(self, new_rates: Dict[str, Dict[str, float]]) -> None:
        if not isinstance(new_rates, dict):
            return
        self.preset = "custom"
        for d, cls_map in new_rates.items():
            if d in self.rates and isinstance(cls_map, dict):
                for c, val in cls_map.items():
                    if c in self.rates[d]:
                        try:
                            num = float(val)
                        except (TypeError, ValueError):
                            continue
                        if math.isfinite(num):
                            self.rates[d][c] = max(0.0, min(200.0, num))

    def set_junction_rates(self, int_id: str, new_rates: Dict[str, Dict[str, float]]) -> None:
        """Set traffic generation rates for a specific junction (e.g. INT_A, INT_B, INT_C, INT_D)."""
        if not isinstance(new_rates, dict):
            return
        self.preset = "custom"
        base = self.junction_rates.setdefault(
            int_id, {d: dict(vals) for d, vals in self.rates.items()}
        )
        acc = self._j_accum.setdefault(
            int_id, {d: {c: random.uniform(0.0, 0.5) for c in vals} for d, vals in base.items()}
        )
        for d, cls_map in new_rates.items():
            if d in base and isinstance(cls_map, dict):
                for c, val in cls_map.items():
                    if c in base[d]:
                        try:
                            num = float(val)
                        except (TypeError, ValueError):
                            continue
                        if math.isfinite(num):
                            base[d][c] = max(0.0, min(200.0, num))
                            acc[d].setdefault(c, 0.0)

    def set_all_junction_rates(self, j_rates: Dict[str, Dict[str, Dict[str, float]]]) -> None:
        if not isinstance(j_rates, dict):
            return
        for iid, rates in j_rates.items():
            self.set_junction_rates(iid, rates)

    def _pick_vehicle_spec(self, cls_name: str) -> tuple[str, TurnIntent]:
        vclass = VehicleClass(cls_name)
        subtype = random.choice(CLASS_SUBTYPES[vclass])
        r = random.random()
        if r < 0.64:
            turn = TurnIntent.STRAIGHT
        elif r < 0.82:
            turn = TurnIntent.LEFT
        else:
            turn = TurnIntent.RIGHT
        return subtype, turn

    def step_requests(self, dt: float) -> list[tuple[str, str, TurnIntent]]:
        """Return list of (approach, subtype, turn_intent) to spawn this tick."""
        if not self.enabled:
            return []
        requests = []
        for approach, cls_map in self.rates.items():
            for cls_name, per_min in cls_map.items():
                if per_min <= 0:
                    continue
                self._accum[approach][cls_name] += (per_min / 60.0) * dt
                if self._accum[approach][cls_name] >= 1.0:
                    self._accum[approach][cls_name] -= 1.0
                    subtype, turn = self._pick_vehicle_spec(cls_name)
                    requests.append((approach, subtype, turn))
        return requests

    def step_requests_per_junction(
        self, dt: float, corridor_order: list[str]
    ) -> list[tuple[str, str, TurnIntent, str | None]]:
        """Return list of (approach, subtype, turn_intent, target_int) using per-junction rates when configured."""
        if not self.enabled:
            return []
        if not self.junction_rates:
            return [(app, sub, turn, None) for app, sub, turn in self.step_requests(dt)]

        requests: list[tuple[str, str, TurnIntent, str | None]] = []
        # Corridor N/S entry uses global/boundary rates
        for approach in ("NORTH", "SOUTH"):
            boundary_int = corridor_order[0] if approach == "NORTH" else corridor_order[-1]
            cls_map = self.junction_rates.get(boundary_int, self.rates).get(approach, self.rates[approach])
            for cls_name, per_min in cls_map.items():
                if per_min <= 0:
                    continue
                self._accum[approach][cls_name] += (per_min / 60.0) * dt
                if self._accum[approach][cls_name] >= 1.0:
                    self._accum[approach][cls_name] -= 1.0
                    subtype, turn = self._pick_vehicle_spec(cls_name)
                    target = random.choice(corridor_order) if turn != TurnIntent.STRAIGHT else boundary_int
                    requests.append((approach, subtype, turn, target))

        # Per-junction E/W cross-street traffic
        for iid in corridor_order:
            j_map = self.junction_rates.get(iid)
            # Scale fallback cross-street rate if no per-junction override so total E/W stays balanced
            for approach in ("EAST", "WEST"):
                if j_map and approach in j_map:
                    cls_map = j_map[approach]
                else:
                    scale = 1.0 / max(1, len(corridor_order))
                    cls_map = {c: v * scale for c, v in self.rates[approach].items()}
                acc = self._j_accum.setdefault(iid, {}).setdefault(
                    approach, {c: random.uniform(0.0, 0.5) for c in self.rates[approach]}
                )
                for cls_name, per_min in cls_map.items():
                    if per_min <= 0:
                        continue
                    acc[cls_name] = acc.get(cls_name, 0.0) + (per_min / 60.0) * dt
                    if acc[cls_name] >= 1.0:
                        acc[cls_name] -= 1.0
                        subtype, turn = self._pick_vehicle_spec(cls_name)
                        requests.append((approach, subtype, turn, iid))
        return requests

    def to_dict(self) -> dict:
        return {
            "preset": self.preset,
            "enabled": self.enabled,
            "rates": self.rates,
            "junction_rates": self.junction_rates,
        }
