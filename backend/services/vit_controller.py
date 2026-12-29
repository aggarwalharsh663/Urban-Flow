"""Live signal control for the VIT campus simulation.

Every call receives what each approach of each junction currently sees and returns, for every
junction, which approach should be green and for how long. Green times come from the same
planner the rest of Urban Flow uses (services.planning.create_signal_plan).

A junction with a camera that cannot be trusted is not controlled at all: its command says
"fixed", and its lights run on their fixed timings until the camera works again.
"""

from __future__ import annotations

from itertools import permutations
from typing import Optional

from pydantic import BaseModel, Field, model_validator

try:
    from services.planning import DIRECTIONS, create_signal_plan
except ImportError:
    from backend.services.planning import DIRECTIONS, create_signal_plan

BEARINGS = {"North": 0, "South": 180, "East": 90, "West": 270}
MIN_GREEN = 5
MAX_WAIT = 60  # an approach that has waited this long is served next
MAX_RED = 90  # a road that looks empty gets a turn after this long: its camera may have missed a bike
MAX_EMERGENCY_HOLD = 90  # an ambulance stuck in traffic may not stop the other roads for ever
YELLOW = 3
ALL_RED = 1


class VitApproach(BaseModel):
    from_deg: float = Field(ge=0, le=360)
    vehicles: int = Field(ge=0, le=500)
    stopped: int = Field(ge=0, le=500)
    wait_seconds: float = Field(ge=0, le=100000)
    emergency: bool = False
    emergency_m: Optional[float] = Field(default=None, ge=0, le=5000)
    red_seconds: Optional[float] = Field(default=None, ge=0, le=1000000)


class VitJunction(BaseModel):
    id: str = Field(pattern=r"^J\d{1,6}$")
    name: str = Field(min_length=1, max_length=100)
    current: int = Field(ge=0, le=7)
    elapsed: float = Field(ge=0, le=1000000)
    approaches: list[VitApproach] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def current_must_exist(self):
        if self.current >= len(self.approaches):
            raise ValueError("current must be the index of one of the approaches.")
        return self


class VitControlInput(BaseModel):
    junctions: list[VitJunction] = Field(min_length=1, max_length=64)
    session: str = Field(default="default", pattern=r"^[\w-]{1,40}$")


def _angle(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def assign_directions(bearings: list[float]) -> list[str]:
    """Label approaches N/S/E/W by the side traffic comes from; distinct labels for up to four."""
    if len(bearings) <= len(DIRECTIONS):
        return list(
            min(
                permutations(DIRECTIONS, len(bearings)),
                key=lambda labels: sum(_angle(b, BEARINGS[d]) ** 2 for b, d in zip(bearings, labels)),
            )
        )
    return [min(DIRECTIONS, key=lambda d: _angle(b, BEARINGS[d])) for b in bearings]


def control_junction(junction: dict, faults: dict[int, str] | None = None) -> dict:
    """faults: approach index -> what is wrong with the camera of that approach."""
    approaches = junction["approaches"]
    current = junction["current"]
    elapsed = junction["elapsed"]
    labels = assign_directions([a["from_deg"] for a in approaches])

    if faults:
        roads = " and ".join(labels[i] for i in sorted(faults))
        return {
            "id": junction["id"],
            "mode": "fixed",
            "approach": current,
            "direction": labels[current],
            "green_seconds": 0,
            "emergency": False,
            "reason": f"Fixed timings: {roads} camera, {next(iter(faults.values()))}",
            "directions": labels,
            "green_times": [],
        }

    counts = {d: 0 for d in DIRECTIONS}
    for label, a in zip(labels, approaches):
        counts[label] += a["vehicles"]
    total = sum(counts.values())
    plan = create_signal_plan(
        counts,
        junction_name=junction["name"],
        source="vit-simulation",
        green_budget=min(120, 40 + 2 * total),
        yellow_seconds=YELLOW,
        all_red_seconds=ALL_RED,
    )
    greens = [plan["green_times"][label] for label in labels]

    def score(i: int) -> float:
        a = approaches[i]
        return a["stopped"] + 0.5 * a["vehicles"] + a["wait_seconds"] / 8

    others = [i for i in range(len(approaches)) if i != current and approaches[i]["vehicles"] > 0]
    forgotten = [i for i, a in enumerate(approaches) if i != current and a["vehicles"] == 0 and (a.get("red_seconds") or 0) >= MAX_RED]
    emergencies = [i for i, a in enumerate(approaches) if a["emergency"]]
    target, reason = current, "Serving traffic"

    if emergencies and not (current in emergencies and others and elapsed >= MAX_EMERGENCY_HOLD):
        target = min(emergencies, key=lambda i: (approaches[i].get("emergency_m") or 0, i != current))
        reason = "Ambulance priority"
    elif elapsed < MIN_GREEN:
        reason = "Minimum green"
    elif not others and not forgotten:
        reason = "No one else waiting"
    elif approaches[current]["vehicles"] == 0 or elapsed >= greens[current]:
        overdue = [i for i in others if approaches[i]["wait_seconds"] >= MAX_WAIT]
        if forgotten:
            target = max(forgotten, key=lambda i: approaches[i]["red_seconds"])
            reason = "Regular turn"
        elif overdue:
            target = max(overdue, key=lambda i: approaches[i]["wait_seconds"])
            reason = "Longest wait first"
        else:
            target = max(others, key=score)
            reason = "Busiest approach next"

    return {
        "id": junction["id"],
        "mode": "adaptive",
        "approach": target,
        "direction": labels[target],
        "green_seconds": greens[target],
        "emergency": bool(emergencies),
        "reason": reason,
        "directions": labels,
        "green_times": greens,
    }


def control_network(junctions: list[dict], cameras: list[dict] | None = None) -> list[dict]:
    """cameras: CameraMonitor.snapshot(), where a camera is called "<junction>:<approach index>"."""
    faults: dict[str, dict[int, str]] = {}
    for cam in cameras or []:
        if cam["fault"]:
            junction, index = cam["camera"].split(":")
            faults.setdefault(junction, {})[int(index)] = cam["problem"]
    return [
        control_junction(j, {i: p for i, p in faults.get(j["id"], {}).items() if i < len(j["approaches"])})
        for j in junctions
    ]
