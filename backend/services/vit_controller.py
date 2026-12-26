"""Live signal control for the VIT campus simulation.

Every call receives what each approach of each junction currently sees and returns, for every
junction, which approach should be green and for how long. Green times come from the same
planner the rest of Urban Flow uses (services.planning.create_signal_plan).
"""

from __future__ import annotations

from itertools import permutations

try:
    from services.planning import DIRECTIONS, create_signal_plan
except ImportError:
    from backend.services.planning import DIRECTIONS, create_signal_plan

BEARINGS = {"North": 0, "South": 180, "East": 90, "West": 270}
MIN_GREEN = 5
MAX_WAIT = 60  # an approach that has waited this long is served next
YELLOW = 3
ALL_RED = 1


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


def control_junction(junction: dict) -> dict:
    approaches = junction["approaches"]
    current = junction["current"]
    elapsed = junction["elapsed"]
    labels = assign_directions([a["from_deg"] for a in approaches])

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
    emergencies = [i for i, a in enumerate(approaches) if a["emergency"]]
    target, reason = current, "Serving traffic"

    if emergencies:
        target = current if current in emergencies else emergencies[0]
        reason = "Ambulance priority"
    elif not others:
        reason = "No one else waiting"
    elif elapsed < MIN_GREEN:
        reason = "Minimum green"
    elif approaches[current]["vehicles"] == 0 or elapsed >= greens[current]:
        overdue = [i for i in others if approaches[i]["wait_seconds"] >= MAX_WAIT]
        if overdue:
            target = max(overdue, key=lambda i: approaches[i]["wait_seconds"])
            reason = "Longest wait first"
        else:
            target = max(others, key=score)
            reason = "Busiest approach next"

    return {
        "id": junction["id"],
        "approach": target,
        "direction": labels[target],
        "green_seconds": greens[target],
        "emergency": bool(emergencies),
        "reason": reason,
        "directions": labels,
        "green_times": greens,
    }


def control_network(junctions: list[dict]) -> list[dict]:
    return [control_junction(j) for j in junctions]
