# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Input checks for the simulator API (FH-1).

Every request body is checked against an explicit schema before an endpoint runs. Unknown fields, wrong
types, numbers out of range and over-long texts are refused. Only the standard library is used, because the
simulator also starts with a plain Python installation.
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable, Iterable, Optional

from simulation.scenario_manager import SCENARIOS
from signals.traffic_light import MOVEMENTS
from traffic.traffic_generator import DENSITY_PRESETS

Check = Callable[[Any, str], Any]


class SchemaError(ValueError):
    """The message names the field and the rule, never the received value."""


def json_int(digits: str) -> int:
    """No field needs more. A number with hundreds of digits cannot become a float, which ended in an internal error."""
    if len(digits) > 20:
        raise ValueError("number too long")
    return int(digits)


def num(low: float, high: float) -> Check:
    def check(value: Any, name: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise SchemaError(f"{name} must be a number")
        if not low <= value <= high:
            raise SchemaError(f"{name} must be between {low:g} and {high:g}")
        return value
    return check


def integer(low: int, high: int) -> Check:
    def check(value: Any, name: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise SchemaError(f"{name} must be a whole number")
        if not low <= value <= high:
            raise SchemaError(f"{name} must be between {low} and {high}")
        return value
    return check


def boolean(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise SchemaError(f"{name} must be true or false")
    return value


def text(max_length: int, pattern: Optional[str] = None) -> Check:
    def check(value: Any, name: str) -> str:
        if not isinstance(value, str) or len(value) > max_length:
            raise SchemaError(f"{name} must be a text of at most {max_length} characters")
        if pattern is not None and not re.fullmatch(pattern, value):
            raise SchemaError(f"{name} has an invalid format")
        return value
    return check


def one_of(choices: Iterable[str], fold: Optional[Callable[[str], str]] = None) -> Check:
    allowed = frozenset(choices)

    def check(value: Any, name: str) -> str:
        if isinstance(value, str) and len(value) <= 64:
            value = fold(value) if fold else value
            if value in allowed:
                return value
        raise SchemaError(f"{name} is not one of the allowed values")
    return check


def nullable(inner: Check) -> Check:
    return lambda value, name: None if value is None else inner(value, name)


def pair(inner: Check) -> Check:
    def check(value: Any, name: str) -> tuple:
        if not isinstance(value, list) or len(value) != 2:
            raise SchemaError(f"{name} must contain two numbers")
        return tuple(inner(item, name) for item in value)
    return check


def mapping(keys: Iterable[str], inner: Check) -> Check:
    allowed = frozenset(keys)

    def check(value: Any, name: str) -> dict:
        if not isinstance(value, dict):
            raise SchemaError(f"{name} must be an object")
        if not value.keys() <= allowed:
            raise SchemaError(f"{name} contains an unknown entry")
        return {key: inner(item, f"{name}.{key}") for key, item in value.items()}
    return check


def record(fields: dict[str, Check], required: Iterable[str] = ()) -> Check:
    needed = tuple(required)

    def check(value: Any, name: str) -> dict:
        if not isinstance(value, dict):
            raise SchemaError(f"{name} must be an object")
        if not value.keys() <= fields.keys():
            raise SchemaError(f"{name} contains an unknown field")
        for key in needed:
            if key not in value:
                raise SchemaError(f"{key} is required")
        prefix = "" if name == "Request" else f"{name}."
        return {key: fields[key](item, prefix + key) for key, item in value.items()}
    return check


def plain_data(max_items: int, max_text: int = 200, max_depth: int = 6) -> Check:
    """Descriptive data that is only stored and shown again, limited in size and depth."""
    def check(value: Any, name: str) -> Any:
        left = max_items

        def walk(item: Any, depth: int) -> None:
            nonlocal left
            left -= 1
            if left < 0 or depth > max_depth:
                raise SchemaError(f"{name} is too large")
            if isinstance(item, dict):
                for key, inner in item.items():
                    if len(key) > max_text:
                        raise SchemaError(f"{name} contains a text that is too long")
                    walk(inner, depth + 1)
            elif isinstance(item, list):
                for inner in item:
                    walk(inner, depth + 1)
            elif isinstance(item, str):
                if len(item) > max_text:
                    raise SchemaError(f"{name} contains a text that is too long")
            elif isinstance(item, float) and not math.isfinite(item):
                raise SchemaError(f"{name} contains an invalid number")

        walk(value, 0)
        return value
    return check


JUNCTIONS = ("INT_A", "INT_B", "INT_C", "INT_D")
APPROACHES = ("NORTH", "SOUTH", "EAST", "WEST")
EMERGENCY = ("Ambulance", "Fire Truck", "Police")
SIDES = ("north", "south", "east", "west")
MAX_TELEMETRY = 20000  # one entry per picture; a recording can take minutes until every side had green

_position = mapping(JUNCTIONS, pair(num(-1000, 1000)))
# The generator itself limits demand to 200 vehicles per minute
_rates = mapping(APPROACHES, mapping(("CAR", "BIKE", "BUS", "TRUCK", "EMERGENCY"), num(0, 10000)))
_junction_rates = mapping(JUNCTIONS, _rates)


def _corridor(value: Any, name: str) -> dict:
    body = record({
        "num_junctions": integer(3, 4), "spacing": num(80, 220), "custom_positions": nullable(_position), "force": boolean,
        "corridor_name": text(120), "scale_meters_per_unit": num(0.001, 100000),
        "corridor_order": plain_data(10, 20), "junction_mapping": plain_data(200), "road_mapping": plain_data(400),
        "approach_mapping": plain_data(100),
    })(value, name)
    if any(abs(x) > 500 for x, _ in (body.get("custom_positions") or {}).values()):
        raise SchemaError("custom_positions out of bounds")
    return body


def _signal_manual(value: Any, name: str) -> dict:
    body = record({
        "int_id": one_of(JUNCTIONS),
        "action": one_of(("RESUME_AUTO", "NS_GREEN", "EW_GREEN", "NS_LEFT", "EW_LEFT", "ALL_RED")),
        "movement": one_of(MOVEMENTS), "color": one_of(("RED", "YELLOW", "GREEN"), str.upper),
    })(value, name)
    if "action" not in body and "movement" not in body:
        raise SchemaError("action or movement is required")
    return body


def clips(max_base64: int) -> Check:
    side = nullable(text(max_base64))

    def telemetry(value: Any, name: str) -> list:
        if not isinstance(value, list) or len(value) > MAX_TELEMETRY:
            raise SchemaError(f"{name} must be a list of at most {MAX_TELEMETRY} entries")
        return plain_data(MAX_TELEMETRY * 40)(value, name)

    return record({"format": one_of(("mp4", "webm")), "telemetry": telemetry, **{s: side for s in SIDES}})


EMPTY = record({})
LOGIN = record({"code": text(256)}, required=("code",))
SCENARIO = record({
    "scenario": one_of(SCENARIOS),
    "custom": nullable(record({
        "signal_mode": one_of(("fixed", "coordinated")), "rates": _rates, "junction_rates": _junction_rates,
        "emergency": nullable(record({
            "subtype": one_of(EMERGENCY), "count": integer(0, 1000), "direction": one_of(APPROACHES, str.upper),
        })),
        "num_junctions": integer(3, 4), "spacing": num(80, 220), "custom_positions": nullable(_position),
    })),
})
SIGNAL_MODE = record({
    "mode": one_of(("fixed", "coordinated")),
    "fixed": record({"ns_green": num(0, 600), "ew_green": num(0, 600), "yellow": num(0, 60), "use_left_phase": boolean}),
    "coordinated": record({
        "offset": num(0, 600), "cycle_length": num(0, 1200), "green_duration": num(0, 600),
        "yellow_duration": num(0, 60), "phase_sequence": one_of(("NS_FIRST", "EW_FIRST")),
    }),
})
SIGNAL_MANUAL = _signal_manual
GENERATOR = record({
    "preset": one_of(DENSITY_PRESETS, str.lower), "rates": _rates, "junction_rates": _junction_rates, "enabled": boolean,
})
CORRIDOR = _corridor
SELECT_JUNCTION = record({"int_id": one_of(JUNCTIONS)}, required=("int_id",))
SPAWN_EMERGENCY = record({
    "approach": one_of(APPROACHES, str.upper), "subtype": one_of(EMERGENCY),
    "turn": one_of(("STRAIGHT", "LEFT", "RIGHT"), str.upper),
})
SIM_CONTROL = record({
    "paused": boolean, "speed_mult": num(0, 100), "restart": boolean, "weather": one_of(("clear", "rain")),
    "time_of_day": num(0, 24), "replay": one_of(("start", "stop", "seek")), "idx": integer(0, 10_000_000),
})
# Bridge messages are validated in detail by simulation.bridge_contracts; this only limits size and depth.
BRIDGE_MESSAGE = plain_data(200, 300)
