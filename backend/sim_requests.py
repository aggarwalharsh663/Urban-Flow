# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
What the backend accepts for the corridor simulator (FH-2). Unknown fields, wrong types and over-long values are
refused here and never reach the simulator, which checks everything again itself (FH-1).
"""
from __future__ import annotations

import asyncio
import json
from typing import Annotated, Any, Literal, Optional, TypeVar

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MAX_BODY_BYTES = 64 * 1024  # the simulator's own limit for these messages
BODY_SECONDS = 10

Junction = Literal["INT_A", "INT_B", "INT_C", "INT_D"]
Text = Annotated[str, Field(min_length=1, max_length=300)]
Number = Annotated[float, Field(allow_inf_nan=False)]
Approach = Annotated[str, Field(pattern=r"^(?i:NORTH|SOUTH|EAST|WEST)$")]
Timestamp = Number | Annotated[str, Field(min_length=1, max_length=64)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Corridor(Strict):
    num_junctions: Literal[3, 4] = None
    spacing: Number = Field(default=None, ge=80, le=220)
    custom_positions: Optional[dict[Junction, Annotated[list[Number], Field(min_length=2, max_length=2)]]] = None
    force: bool = None
    corridor_name: str = Field(default=None, max_length=120)
    scale_meters_per_unit: Number = Field(default=None, ge=0.001, le=100000)
    # Descriptions that the simulator only stores and shows again. It limits their depth and number of entries.
    corridor_order: list[Annotated[str, Field(max_length=20)]] = Field(default=None, max_length=9)
    junction_mapping: Any = None
    road_mapping: Any = None
    approach_mapping: Any = None


class SelectJunction(Strict):
    int_id: Junction


class SignalDecision(Strict):
    schema_version: Text
    message_id: Text
    junction_id: Junction
    approach: Approach
    proposed_phase: Text
    proposed_green_duration: Number
    decision_reason: Text
    decision_timestamp: Timestamp
    cycle_id: int | Text = None
    yellow_clearance_s: Number = None
    all_red_clearance_s: Number = None


class PlatoonEvent(Strict):
    schema_version: Text
    message_id: Text
    source_junction: Junction
    destination_junction: Junction
    release_time: Timestamp
    estimated_arrival_time: Timestamp
    estimated_vehicle_count: int = Field(ge=0, le=100000)
    estimated_speed_mps: Number
    travel_distance_m: Number
    approach: Approach = None
    estimated_arrivals: Number = None
    travel_time_s: Number = None
    arrival_window: Annotated[list[Number], Field(min_length=2, max_length=2)] = None
    required_clearance_s: Number = None
    retention_lambda: Number = None


class EmergencyEvent(Strict):
    schema_version: Text
    message_id: Text
    emergency_id: Text
    vehicle_type: Text
    source_junction: Junction
    destination_route: Annotated[list[Junction], Field(min_length=1, max_length=8)]
    approach: Approach
    estimated_arrival_time: Timestamp
    confidence: Number
    confirmation_status: Text
    source: Text = None
    timestamp: Timestamp = None


class BridgeControl(Strict):
    action: Literal["start", "pause", "resume", "stop"]

    @field_validator("action", mode="before")
    @classmethod
    def ignore_case(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class Scenario(Strict):
    scenario: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class TrafficSource(Strict):
    source: str = Field(min_length=1, max_length=64)


class CameraObservation(Strict):
    """traffic_input.py checks the counts in `approaches`."""
    junction_id: Text
    approaches: Any
    timestamp: Optional[Timestamp] = None
    observation_id: Optional[Text] = None
    expected_junction_id: Optional[Text] = None


class ControlMode(Strict):
    mode: str = Field(min_length=1, max_length=64)


class SimulateEmergency(Strict):
    source_junction: Junction = "INT_A"
    destination_route: Annotated[list[Junction], Field(min_length=1, max_length=8)] = ["INT_A", "INT_B", "INT_C"]
    approach: Approach = "NORTH"
    eta_seconds: Number = Field(default=6.0, ge=0, le=3600)


Model = TypeVar("Model", bound=Strict)


def _short_int(digits: str) -> int:
    """No field needs more. A number with hundreds of digits cannot become a float, which ended in an internal error."""
    if len(digits) > 20:
        raise ValueError("number too long")
    return int(digits)


def _no_constants(_name: str) -> None:
    raise ValueError("NaN and Infinity are not valid JSON")


async def _bounded(request: Request) -> bytes:
    length = request.headers.get("content-length", "0")
    if not (length.isascii() and length.isdigit()):
        raise HTTPException(status_code=400, detail="Invalid Content-Length")
    body = bytearray()
    if len(length) <= 12 and int(length) <= MAX_BODY_BYTES:
        async for part in request.stream():  # counted again, the header may be missing or wrong
            body += part
            if len(body) > MAX_BODY_BYTES:
                break
        else:
            return bytes(body)
    raise HTTPException(status_code=413, detail="The request is too large")


async def read_body(request: Request, model: type[Model], empty: Optional[dict] = None) -> dict:
    """
    The checked fields the caller sent. Call it after the caller's rights are checked. `empty` is used if there is no body.
    """
    try:
        raw = await asyncio.wait_for(_bounded(request), BODY_SECONDS)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=408, detail="The request took too long") from None
    if not raw and empty is not None:
        return model.model_validate(empty).model_dump()
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(status_code=415, detail="Content-Type must be application/json")
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=_no_constants, parse_int=_short_int)
    except (ValueError, RecursionError):
        raise HTTPException(status_code=400, detail="Invalid JSON") from None
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="The JSON body must be an object")
    try:
        checked = model.model_validate(data)
    except (ValidationError, RecursionError) as problem:
        first = problem.errors(include_url=False, include_input=False)[0] if isinstance(problem, ValidationError) else {"loc": (), "msg": "too deep"}
        # A field name can come from the caller, so it is shortened
        where = ".".join(str(part)[:40] for part in first["loc"][:4])
        raise HTTPException(status_code=400, detail=f"{where}: {first['msg'][:200]}" if where else first["msg"][:200]) from None
    return checked.model_dump(exclude_unset=empty is None)
