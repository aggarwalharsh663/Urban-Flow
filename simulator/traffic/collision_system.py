# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Intelligent Driver Model (IDM) car-following, red-light stopping, and collision prevention."""
from __future__ import annotations
import math
from typing import Dict, List, Optional, Tuple
from traffic.vehicle import Vehicle, TurnIntent
from traffic.route_manager import (
    INTERSECTIONS,
    INTERSECTION_HALF,
    STOP_LINE_DIST,
    nearest_intersection_ahead,
)


def _approach_from_heading(heading: float) -> str:
    """Return approach direction (NORTH, SOUTH, EAST, WEST) based on vehicle travel heading."""
    hx = math.sin(heading)
    hz = math.cos(heading)
    if abs(hz) >= abs(hx):
        return "NORTH" if hz > 0 else "SOUTH"  # moving +Z means coming from NORTH
    return "WEST" if hx > 0 else "EAST"        # moving +X means coming from WEST


def _is_in_intersection(x: float, z: float) -> Optional[str]:
    for iid, (ix, iz) in INTERSECTIONS.items():
        if abs(x - ix) < INTERSECTION_HALF and abs(z - iz) < INTERSECTION_HALF:
            return iid
    return None


def compute_vehicle_acceleration(
    v: Vehicle,
    all_vehicles: List[Vehicle],
    signal_states: Dict[str, Dict[str, str]],
    dt: float,
) -> float:
    """Compute longitudinal acceleration using IDM + signal stop-line + intersection clearance."""
    hx = math.sin(v.heading)
    hz = math.cos(v.heading)

    v0 = v.max_speed
    # Slow down slightly during sharp turns
    if v.turn_intent != TurnIntent.STRAIGHT and _is_in_intersection(v.x, v.z):
        v0 = min(v0, 9.5)

    # 1. Find nearest leading or crossing vehicle ahead using oriented bounding extents
    min_gap = 1e9
    lead_speed = v0
    vx, vz = v.x, v.z
    half_len_v = 0.5 * v.length
    half_wid_v = 0.5 * v.width
    for other in all_vehicles:
        if other.id == v.id or other.completed:
            continue
        dx = other.x - vx
        if dx > 45.0 or dx < -45.0:
            continue
        dz = other.z - vz
        if dz > 45.0 or dz < -45.0:
            continue
        forward = dx * hx + dz * hz
        if forward <= -0.25 * v.length or forward > 45.0:
            continue
        ohx = math.sin(other.heading)
        ohz = math.cos(other.heading)
        dot = hx * ohx + hz * ohz
        dot_cross = -hz * ohx + hx * ohz
        hl_o = 0.5 * other.length
        hw_o = 0.5 * other.width
        other_lat_ext = abs(dot_cross) * hl_o + abs(dot) * hw_o
        other_fwd_ext = abs(dot) * hl_o + abs(dot_cross) * hw_o

        lateral = abs(-dz * hx + dx * hz)
        safe_lat = half_wid_v + other_lat_ext + 0.35
        if lateral < safe_lat:
            if dot > 0.35 or forward < 18.0:
                net_gap = forward - (half_len_v + other_fwd_ext)
                if net_gap < min_gap:
                    min_gap = net_gap
                    lead_speed = other.speed * max(0.0, dot)

    # 2. Check upcoming traffic signal stop line
    iid, dist_to_center = nearest_intersection_ahead(v.x, v.z, v.heading)
    if iid is not None:
        dist_to_stop = dist_to_center - STOP_LINE_DIST - half_len_v
        in_box = _is_in_intersection(v.x, v.z) == iid
        # Check signal if approaching stop line (and not already deep inside intersection box)
        if (-1.5 < dist_to_stop < 60.0) and (not in_box or dist_to_stop > -1.0):
            app = _approach_from_heading(v.heading)
            mov_key = f"{app}_THRU"
            if v.turn_intent == TurnIntent.LEFT:
                mov_key = f"{app}_LEFT"
            elif v.turn_intent == TurnIntent.RIGHT:
                mov_key = f"{app}_RIGHT"

            sig = signal_states.get(iid, {}).get(mov_key, "GREEN")
            must_stop = False
            if sig == "RED":
                must_stop = True
            elif sig == "YELLOW":
                # Dilemma-zone check: stop if physically able to stop before the line
                min_stop_dist = (v.speed * v.speed) / (2.0 * 8.5)
                must_stop = dist_to_stop >= max(0.0, min_stop_dist)

            if must_stop:
                if dist_to_stop <= 0.6 and v.speed < 1.5:
                    v.speed = 0.0
                    return -9.5
                if dist_to_stop <= 0.9:
                    return -9.5
                gap_to_line = max(0.05, dist_to_stop - 0.5)
                if gap_to_line < min_gap:
                    min_gap = gap_to_line
                    lead_speed = 0.0
            elif sig == "GREEN" and dist_to_stop < 8.0 and not v.is_emergency:
                # Anti-gridlock: wait if any vehicle from a different direction is still clearing the intersection
                for other in all_vehicles:
                    if other.id == v.id or other.completed:
                        continue
                    if _is_in_intersection(other.x, other.z) == iid:
                        if _approach_from_heading(other.heading) != app:
                            gap_to_line = max(0.2, dist_to_stop)
                            if gap_to_line < min_gap:
                                min_gap = gap_to_line
                                lead_speed = 0.0
                            break

    # 3. IDM acceleration formula
    a = v.max_accel
    b = v.comfort_decel
    s0 = 2.2  # minimum bumper-to-bumper gap (m)
    T = 1.35  # safe time headway (s)

    free_term = 1.0 - (v.speed / max(v0, 0.5)) ** 4
    if min_gap < 1e8:
        s = max(0.1, min_gap)
        dv = v.speed - lead_speed
        s_star = s0 + max(0.0, v.speed * T + (v.speed * dv) / (2.0 * math.sqrt(a * b)))
        interaction = (s_star / s) ** 2
        accel = a * (free_term - interaction)
    else:
        accel = a * free_term

    # Progressive hard-brake when dangerously close (smoothly reaches 0 without snapping)
    if min_gap < 1.2:
        if min_gap < 0.45 and v.speed < 0.8:
            v.speed = 0.0
        return -9.5

    # Clamp extreme deceleration
    return max(-9.5, min(a, accel))
