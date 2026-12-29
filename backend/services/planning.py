# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone

try:
    from security_config import (
        MAX_JUNCTION_NAME_LENGTH,
        MAX_VEHICLE_COUNT,
        sanitize_junction_name,
    )
except ImportError:
    from backend.security_config import (
        MAX_JUNCTION_NAME_LENGTH,
        MAX_VEHICLE_COUNT,
        sanitize_junction_name,
    )

DIRECTIONS = ("North", "South", "East", "West")
DEFAULT_GREEN_BUDGET = 120
DEFAULT_YELLOW_SECONDS = 3
DEFAULT_ALL_RED_SECONDS = 0


def whole_seconds(value, name: str) -> int:
    """A time in seconds as an int. Text, true/false, nothing, NaN and infinity are refused (UF-22)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a number of seconds.")
    return int(value)


def calculate_green_times(
    counts: dict[str, int],
    green_budget: int = DEFAULT_GREEN_BUDGET,
) -> dict[str, int]:
    """Allocate exact green_budget seconds proportionally with adaptive floor and cap."""
    if not isinstance(counts, dict) or set(counts) != set(DIRECTIONS):
        raise ValueError("Counts must include North, South, East, and West.")
    for direction in DIRECTIONS:
        val = counts[direction]
        if isinstance(val, bool):
            raise ValueError(f"Vehicle count for {direction} cannot be a boolean.")
        if not isinstance(val, int) or val < 0:
            raise ValueError(f"Vehicle count for {direction} must be a non-negative integer.")
        if val > MAX_VEHICLE_COUNT:
            raise ValueError(f"Vehicle count for {direction} ({val}) exceeds maximum limit ({MAX_VEHICLE_COUNT}).")

    green_budget = max(20, min(600, whole_seconds(green_budget, "green_budget")))
    min_floor = max(5, int(green_budget * 0.10))
    max_cap = min(int(green_budget * 0.65), green_budget - (len(DIRECTIONS) - 1) * min_floor)

    times = {direction: min_floor for direction in DIRECTIONS}
    remaining = green_budget - sum(times.values())
    weights = {direction: counts[direction] for direction in DIRECTIONS}

    while remaining > 0:
        active = [direction for direction in DIRECTIONS if times[direction] < max_cap]
        if not active:
            for direction in DIRECTIONS:
                if remaining <= 0:
                    break
                times[direction] += 1
                remaining -= 1
            break

        active_weight = sum(weights[direction] for direction in active)
        if active_weight == 0:
            weights = {direction: 1 for direction in active}
            active_weight = len(active)

        shares = {direction: remaining * weights[direction] / active_weight for direction in active}
        capped = [
            direction
            for direction in active
            if shares[direction] >= max_cap - times[direction]
        ]
        if capped:
            for direction in capped:
                allowance = max_cap - times[direction]
                times[direction] += allowance
                remaining -= allowance
                weights[direction] = 0
            continue

        floors = {direction: int(shares[direction]) for direction in active}
        for direction, seconds in floors.items():
            times[direction] += seconds
        remainder = remaining - sum(floors.values())
        ranking = sorted(
            active,
            key=lambda direction: (shares[direction] - floors[direction], weights[direction], -DIRECTIONS.index(direction)),
            reverse=True,
        )
        for direction in ranking[:remainder]:
            times[direction] += 1
        remaining = 0

    return times


def create_signal_plan(
    counts: dict[str, int],
    junction_name: str = "Demo Junction",
    source: str = "simulated",
    original_url: str | None = None,
    annotated_url: str | None = None,
    detection_count: int | None = None,
    detections: list[dict] | None = None,
    analysis_note: str | None = None,
    analysis_provider: str | None = None,
    green_budget: int = DEFAULT_GREEN_BUDGET,
    yellow_seconds: int = DEFAULT_YELLOW_SECONDS,
    all_red_seconds: int = DEFAULT_ALL_RED_SECONDS,
) -> dict:
    junction_name = sanitize_junction_name(junction_name)
    cycle_budget = max(40, min(600, whole_seconds(green_budget, "green_budget")))
    yellow_seconds = max(1, min(10, whole_seconds(yellow_seconds, "yellow_seconds")))
    all_red_seconds = max(0, min(10, whole_seconds(all_red_seconds, "all_red_seconds")))
    clearance_total = (yellow_seconds + all_red_seconds) * len(DIRECTIONS)
    min_green_total = len(DIRECTIONS) * 5
    if cycle_budget < clearance_total + min_green_total:
        raise ValueError(
            f"Cycle budget ({cycle_budget}s) is too small to accommodate {clearance_total}s of "
            f"yellow/all-red clearance plus the {min_green_total}s minimum green allocation."
        )
    effective_green_budget = cycle_budget - clearance_total

    green_times = calculate_green_times(counts, green_budget=effective_green_budget)
    busiest = max(DIRECTIONS, key=lambda direction: (counts[direction], -DIRECTIONS.index(direction)))
    total_green = sum(green_times.values())
    total_full_cycle = total_green + clearance_total

    red_times = {
        direction: max(
            0,
            total_full_cycle - green_times[direction] - yellow_seconds - all_red_seconds,
        )
        for direction in DIRECTIONS
    }
    red_yellow_times = {
        direction: max(0, total_full_cycle - green_times[direction])
        for direction in DIRECTIONS
    }

    return {
        "report_id": uuid.uuid4().hex,
        "junction_name": junction_name.strip() or "Demo Junction",
        "analysed_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "counts": counts,
        "total_vehicle_count": sum(counts.values()),
        "model_detection_count": detection_count,
        "green_times": green_times,
        "red_times": red_times,
        "red_yellow_times": red_yellow_times,
        "yellow_seconds": yellow_seconds,
        "all_red_seconds": all_red_seconds,
        "status": {
            direction: "Low" if counts[direction] < 5 else "Medium" if counts[direction] < 15 else "High"
            for direction in DIRECTIONS
        },
        "explanation": (
            (
                f"No vehicles were entered, so each approach received an equal {green_times[DIRECTIONS[0]]}-second green time "
                f"({red_times[DIRECTIONS[0]]}s red, {red_yellow_times[DIRECTIONS[0]]}s total red+yellow wait time)."
                if source == "simulated"
                else f"No vehicles were detected in any direction, so each approach received an equal {green_times[DIRECTIONS[0]]}-second green time "
                f"({red_times[DIRECTIONS[0]]}s red, {red_yellow_times[DIRECTIONS[0]]}s total red+yellow wait time)."
            )
            if sum(counts.values()) == 0
            else f"{busiest} received {green_times[busiest]}s green ({red_times[busiest]}s red, {red_yellow_times[busiest]}s total red+yellow wait, "
            f"{round(green_times[busiest] / total_green * 100)}% of {total_full_cycle}s cycle) "
            f"because it had the highest detected traffic volume ({counts[busiest]} vehicles)."
        ),
        "cycle": {
            "total_green_seconds": total_green,
            "yellow_seconds_per_phase": yellow_seconds,
            "all_red_seconds_per_phase": all_red_seconds,
            "estimated_full_cycle_seconds": total_full_cycle,
        },
        "original_url": original_url,
        "annotated_url": annotated_url,
        "detections": detections or [],
        "analysis_note": analysis_note,
        "analysis_provider": analysis_provider,
        "safety_note": f"Configurable plan ({total_full_cycle}s cycle budget). Timings require validation by traffic authorities.",
    }
