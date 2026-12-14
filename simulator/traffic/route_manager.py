# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Road network geometry, configurable 3-4 intersection corridor, road segments, and smooth turn waypoint generator."""
from __future__ import annotations
import math
from typing import Dict, List, Optional, Tuple
from traffic.vehicle import TurnIntent

# Corridor intersections along Z axis (x=0):
# NORTH = -Z, SOUTH = +Z, EAST = +X, WEST = -X
INTERSECTIONS: Dict[str, Tuple[float, float]] = {
    "INT_A": (0.0, -120.0),
    "INT_B": (0.0, 0.0),      # Hero central 4-way intersection
    "INT_C": (0.0, 120.0),
    "INT_D": (0.0, 240.0),
}

CORRIDOR_ORDER: List[str] = ["INT_A", "INT_B", "INT_C", "INT_D"]
ROAD_SEGMENTS: List[dict] = []

# Lane offsets from road centerline (Indian left-side driving: 3 lanes per direction, 3.5m each)
# Lane 0 = inner (right turn), Lane 1 = middle (straight), Lane 2 = outer (straight / left turn)
LANE_OFFSETS = [2.25, 5.75, 9.25]

STOP_LINE_DIST = 15.5
INTERSECTION_HALF = 12.5
CORRIDOR_Z_MIN = -220.0
CORRIDOR_Z_MAX = 340.0
CROSS_X_MIN = -135.0
CROSS_X_MAX = 135.0


def _rebuild_road_segments() -> None:
    ROAD_SEGMENTS.clear()
    for i in range(len(CORRIDOR_ORDER) - 1):
        src = CORRIDOR_ORDER[i]
        dst = CORRIDOR_ORDER[i + 1]
        sx, sz = INTERSECTIONS[src]
        dx, dz = INTERSECTIONS[dst]
        dist = round(math.hypot(dx - sx, dz - sz), 2)
        ROAD_SEGMENTS.append({
            "road_id": f"SEG_{src}_{dst}_SB",
            "source_junction": src,
            "destination_junction": dst,
            "distance_meters": dist,
            "direction": "SOUTHBOUND",
            "lanes": 3,
            "start": [sx, sz],
            "end": [dx, dz],
        })
        ROAD_SEGMENTS.append({
            "road_id": f"SEG_{dst}_{src}_NB",
            "source_junction": dst,
            "destination_junction": src,
            "distance_meters": dist,
            "direction": "NORTHBOUND",
            "lanes": 3,
            "start": [dx, dz],
            "end": [sx, sz],
        })


def configure_corridor(
    num_junctions: int = 4,
    spacing: float = 120.0,
    custom_positions: Optional[Dict[str, Tuple[float, float]]] = None,
) -> dict:
    """Configure a 3- or 4-junction corridor and update road segments & corridor bounds."""
    global CORRIDOR_Z_MIN, CORRIDOR_Z_MAX
    count = max(3, min(4, int(num_junctions)))
    step = max(80.0, min(220.0, float(spacing)))
    ids = ["INT_A", "INT_B", "INT_C", "INT_D"][:count]

    new_ints: Dict[str, Tuple[float, float]] = {}
    if custom_positions and all(iid in custom_positions for iid in ids):
        for iid in ids:
            px, pz = custom_positions[iid]
            new_ints[iid] = (float(px), float(pz))
    else:
        for idx, iid in enumerate(ids):
            new_ints[iid] = (0.0, (idx - 1) * step)

    INTERSECTIONS.clear()
    INTERSECTIONS.update(new_ints)
    CORRIDOR_ORDER[:] = ids

    zs = [pos[1] for pos in INTERSECTIONS.values()]
    CORRIDOR_Z_MIN = min(zs) - 100.0
    CORRIDOR_Z_MAX = max(zs) + 100.0
    _rebuild_road_segments()
    return get_corridor_config()


def get_corridor_config() -> dict:
    """Return current corridor topology, intersection coordinates, and connecting road segments."""
    return {
        "num_junctions": len(CORRIDOR_ORDER),
        "corridor_order": list(CORRIDOR_ORDER),
        "intersections": {
            iid: {"x": pos[0], "z": pos[1]} for iid, pos in INTERSECTIONS.items()
        },
        "road_segments": [dict(seg) for seg in ROAD_SEGMENTS],
        "z_min": CORRIDOR_Z_MIN,
        "z_max": CORRIDOR_Z_MAX,
        "cross_x_min": CROSS_X_MIN,
        "cross_x_max": CROSS_X_MAX,
    }


_rebuild_road_segments()


def _quadratic_bezier(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    steps: int = 10,
) -> List[Tuple[float, float]]:
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
        z = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
        pts.append((x, z))
    return pts


def get_lane_coord(approach: str, lane: int, int_pos: Tuple[float, float]) -> Tuple[float, float, float, float]:
    """Return (unit_dx, unit_dz, lateral_x, lateral_z) for an approach at an intersection (RHD: drive on left)."""
    ix, iz = int_pos
    off = LANE_OFFSETS[lane]
    if approach == "NORTH":
        # Coming from North (-Z), moving South (+Z), on x > 0 (left) side
        return (0.0, 1.0, ix + off, iz)
    elif approach == "SOUTH":
        # Coming from South (+Z), moving North (-Z), on x < 0 (left) side
        return (0.0, -1.0, ix - off, iz)
    elif approach == "WEST":
        # Coming from West (-X), moving East (+X), on z < 0 (left) side
        return (1.0, 0.0, ix, iz - off)
    else:  # EAST
        # Coming from East (+X), moving West (-X), on z > 0 (left) side
        return (-1.0, 0.0, ix, iz + off)


def get_stop_line_pos(approach: str, lane: int, int_id: str) -> Tuple[float, float]:
    ix, iz = INTERSECTIONS[int_id]
    off = LANE_OFFSETS[lane]
    if approach == "NORTH":
        return (ix + off, iz - STOP_LINE_DIST)
    elif approach == "SOUTH":
        return (ix - off, iz + STOP_LINE_DIST)
    elif approach == "WEST":
        return (ix - STOP_LINE_DIST, iz - off)
    else:  # EAST
        return (ix + STOP_LINE_DIST, iz + off)


def build_route(
    approach: str,
    turn_intent: TurnIntent,
    lane: int,
    target_int_id: str = "INT_B",
    start_at_corridor_entry: bool = True,
) -> List[Tuple[float, float]]:
    """Build a continuous multi-waypoint route through the corridor or cross-street (Indian left-side driving)."""
    if target_int_id not in INTERSECTIONS:
        target_int_id = CORRIDOR_ORDER[min(1, len(CORRIDOR_ORDER) - 1)]
    ix, iz = INTERSECTIONS[target_int_id]
    off = LANE_OFFSETS[lane]

    # Full corridor straight routes for NORTH/SOUTH when going straight
    if approach == "NORTH" and turn_intent == TurnIntent.STRAIGHT:
        return [(ix + off, CORRIDOR_Z_MIN), (ix + off, CORRIDOR_Z_MAX)]
    if approach == "SOUTH" and turn_intent == TurnIntent.STRAIGHT:
        return [(ix - off, CORRIDOR_Z_MAX), (ix - off, CORRIDOR_Z_MIN)]

    if approach == "WEST" and turn_intent == TurnIntent.STRAIGHT:
        return [(CROSS_X_MIN, iz - off), (CROSS_X_MAX, iz - off)]
    if approach == "EAST" and turn_intent == TurnIntent.STRAIGHT:
        return [(CROSS_X_MAX, iz + off), (CROSS_X_MIN, iz + off)]

    # Turning routes at target_int_id
    if approach == "NORTH":
        if start_at_corridor_entry or target_int_id == CORRIDOR_ORDER[0]:
            start = (ix + off, CORRIDOR_Z_MIN)
        else:
            start = (ix + off, iz - 90.0)
        entry = (ix + off, iz - STOP_LINE_DIST)
        if turn_intent == TurnIntent.LEFT:
            # North -> East (+X, z = iz - LANE_OFFSETS[2])
            exit_pt = (ix + STOP_LINE_DIST, iz - LANE_OFFSETS[2])
            ctrl = (ix + off, iz - LANE_OFFSETS[2])
            end = (CROSS_X_MAX, iz - LANE_OFFSETS[2])
        else:  # RIGHT
            # North -> West (-X, z = iz + LANE_OFFSETS[0])
            exit_pt = (ix - STOP_LINE_DIST, iz + LANE_OFFSETS[0])
            ctrl = (ix + off, iz + LANE_OFFSETS[0])
            end = (CROSS_X_MIN, iz + LANE_OFFSETS[0])
        return [start] + _quadratic_bezier(entry, ctrl, exit_pt, 10) + [end]

    if approach == "SOUTH":
        if start_at_corridor_entry or target_int_id == CORRIDOR_ORDER[-1]:
            start = (ix - off, CORRIDOR_Z_MAX)
        else:
            start = (ix - off, iz + 90.0)
        entry = (ix - off, iz + STOP_LINE_DIST)
        if turn_intent == TurnIntent.LEFT:
            # South -> West (-X, z = iz + LANE_OFFSETS[2])
            exit_pt = (ix - STOP_LINE_DIST, iz + LANE_OFFSETS[2])
            ctrl = (ix - off, iz + LANE_OFFSETS[2])
            end = (CROSS_X_MIN, iz + LANE_OFFSETS[2])
        else:  # RIGHT
            # South -> East (+X, z = iz - LANE_OFFSETS[0])
            exit_pt = (ix + STOP_LINE_DIST, iz - LANE_OFFSETS[0])
            ctrl = (ix - off, iz - LANE_OFFSETS[0])
            end = (CROSS_X_MAX, iz - LANE_OFFSETS[0])
        return [start] + _quadratic_bezier(entry, ctrl, exit_pt, 10) + [end]

    if approach == "WEST":
        start = (CROSS_X_MIN, iz - off)
        entry = (ix - STOP_LINE_DIST, iz - off)
        if turn_intent == TurnIntent.LEFT:
            # West -> North (-Z, x = ix - LANE_OFFSETS[2])
            exit_pt = (ix - LANE_OFFSETS[2], iz - STOP_LINE_DIST)
            ctrl = (ix - LANE_OFFSETS[2], iz - off)
            end = (ix - LANE_OFFSETS[2], CORRIDOR_Z_MIN)
        else:  # RIGHT
            # West -> South (+Z, x = ix + LANE_OFFSETS[0])
            exit_pt = (ix + LANE_OFFSETS[0], iz + STOP_LINE_DIST)
            ctrl = (ix + LANE_OFFSETS[0], iz - off)
            end = (ix + LANE_OFFSETS[0], CORRIDOR_Z_MAX)
        return [start] + _quadratic_bezier(entry, ctrl, exit_pt, 10) + [end]

    # EAST
    start = (CROSS_X_MAX, iz + off)
    entry = (ix + STOP_LINE_DIST, iz + off)
    if turn_intent == TurnIntent.LEFT:
        # East -> South (+Z, x = ix + LANE_OFFSETS[2])
        exit_pt = (ix + LANE_OFFSETS[2], iz + STOP_LINE_DIST)
        ctrl = (ix + LANE_OFFSETS[2], iz + off)
        end = (ix + LANE_OFFSETS[2], CORRIDOR_Z_MAX)
    else:  # RIGHT
        # East -> North (-Z, x = ix - LANE_OFFSETS[0])
        exit_pt = (ix - LANE_OFFSETS[0], iz - STOP_LINE_DIST)
        ctrl = (ix - LANE_OFFSETS[0], iz + off)
        end = (ix - LANE_OFFSETS[0], CORRIDOR_Z_MIN)
    return [start] + _quadratic_bezier(entry, ctrl, exit_pt, 10) + [end]


def nearest_intersection_ahead(v_x: float, v_z: float, heading: float) -> Tuple[str | None, float]:
    """Return (int_id, signed_distance_to_center) for the nearest intersection ahead of vehicle."""
    hx = math.sin(heading)
    hz = math.cos(heading)
    best_id = None
    best_dist = 1e9
    for iid, (ix, iz) in INTERSECTIONS.items():
        dx = ix - v_x
        dz = iz - v_z
        forward = dx * hx + dz * hz
        lateral = abs(-dz * hx + dx * hz)
        if forward > -INTERSECTION_HALF and lateral < 13.0 and forward < best_dist:
            best_dist = forward
            best_id = iid
    return best_id, best_dist
