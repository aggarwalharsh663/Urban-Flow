# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Manages all active vehicles, spawning, waypoint navigation, and completed stats."""
from __future__ import annotations
import math
import random
from typing import Callable, Dict, List, Optional
from traffic.vehicle import Vehicle, VehicleClass, TurnIntent, VEHICLE_SPECS
from traffic.route_manager import (
    INTERSECTIONS,
    INTERSECTION_HALF,
    build_route,
    CORRIDOR_ORDER,
)
from traffic.collision_system import compute_vehicle_acceleration
from traffic.traffic_generator import TrafficGenerator


class VehicleManager:
    def __init__(self) -> None:
        self.vehicles: List[Vehicle] = []
        self.generator = TrafficGenerator()
        self._counters: Dict[str, int] = {"CAR": 0, "BIKE": 0, "BUS": 0, "TRUCK": 0, "AMB": 0, "FIRE": 0, "POL": 0}
        self.completed_vehicles: List[dict] = []
        self.max_vehicles: int = 100

    def reset(self) -> None:
        self.vehicles.clear()
        self.completed_vehicles.clear()
        self._counters = {k: 0 for k in self._counters}

    def _next_id(self, subtype: str) -> str:
        prefix = VEHICLE_SPECS[subtype]["prefix"]
        self._counters[prefix] = self._counters.get(prefix, 0) + 1
        return f"{prefix}_{self._counters[prefix]:03d}"

    def _choose_lane(self, turn: TurnIntent) -> int:
        if turn == TurnIntent.RIGHT:
            return 0
        if turn == TurnIntent.LEFT:
            return 2
        return random.choice([1, 2])

    def spawn_vehicle(
        self,
        approach: str,
        subtype: str,
        turn_intent: TurnIntent,
        sim_time: float,
        target_int: Optional[str] = None,
        force: bool = False,
        start_at_corridor_entry: bool = True,
    ) -> Optional[Vehicle]:
        if len(self.vehicles) >= self.max_vehicles and not force:
            return None

        if target_int is None:
            if approach in ("NORTH", "SOUTH"):
                target_int = CORRIDOR_ORDER[min(1, len(CORRIDOR_ORDER) - 1)] if turn_intent == TurnIntent.STRAIGHT else random.choice(CORRIDOR_ORDER)
            else:
                target_int = CORRIDOR_ORDER[min(1, len(CORRIDOR_ORDER) - 1)] if random.random() < 0.65 else random.choice(CORRIDOR_ORDER)

        lane = self._choose_lane(turn_intent)
        waypoints = build_route(
            approach,
            turn_intent,
            lane,
            target_int,
            start_at_corridor_entry=start_at_corridor_entry,
        )
        x0, z0 = waypoints[0]

        # Ensure spawn clearance (account for long buses/trucks)
        if not force:
            for other in self.vehicles:
                min_clear = 0.5 * (other.length + 9.5) + 3.0
                if math.hypot(other.x - x0, other.z - z0) < min_clear:
                    return None

        vid = self._next_id(subtype)
        v = Vehicle.create(vid, subtype, approach, turn_intent, lane, waypoints, sim_time)
        self.vehicles.append(v)
        return v

    def step(
        self,
        dt: float,
        sim_time: float,
        signal_states: Dict[str, Dict[str, str]],
        on_vehicle_completed: Optional[Callable[[Vehicle], None]] = None,
    ) -> None:
        # 1. Spawn from generator (supports per-junction volumes)
        for approach, subtype, turn, target_int in self.generator.step_requests_per_junction(dt, CORRIDOR_ORDER):
            self.spawn_vehicle(approach, subtype, turn, sim_time, target_int=target_int)

        # 2. Compute accelerations synchronously against pre-step positions
        accels = [
            compute_vehicle_acceleration(v, self.vehicles, signal_states, dt)
            for v in self.vehicles
        ]

        # 3. Update speeds, enforce oriented overlap guard, and advance positions
        alive: List[Vehicle] = []
        for v, accel in zip(self.vehicles, accels):
            v.braking = accel < -0.6
            v.speed = max(0.0, min(v.max_speed, v.speed + accel * dt))
            v.travel_time += dt

            if v.speed < 0.5:
                v.wait_time += dt
                v.status = "STOPPED"
                if not v.was_stopped:
                    v.stops += 1
                    v.was_stopped = True
            else:
                v.was_stopped = False
                v.status = "EMERGENCY" if v.is_emergency else ("BRAKING" if v.braking else "MOVING")

            # Oriented physical overlap guard: never move into an overlapping or crossing vehicle ahead
            hx = math.sin(v.heading)
            hz = math.cos(v.heading)
            half_len_v = 0.5 * v.length
            half_wid_v = 0.5 * v.width
            for other in self.vehicles:
                if other.id == v.id or other.completed:
                    continue
                dx = other.x - v.x
                if dx > 16.0 or dx < -16.0:
                    continue
                dz = other.z - v.z
                if dz > 16.0 or dz < -16.0:
                    continue
                fwd = dx * hx + dz * hz
                if fwd <= -0.25 * v.length:
                    continue
                ohx = math.sin(other.heading)
                ohz = math.cos(other.heading)
                dot = hx * ohx + hz * ohz
                dot_cross = -hz * ohx + hx * ohz
                hl_o = 0.5 * other.length
                hw_o = 0.5 * other.width
                other_fwd_ext = abs(dot) * hl_o + abs(dot_cross) * hw_o
                other_lat_ext = abs(dot_cross) * hl_o + abs(dot) * hw_o
                if fwd < half_len_v + other_fwd_ext + 0.8:
                    lat = abs(-dz * hx + dx * hz)
                    if lat < half_wid_v + other_lat_ext + 0.25:
                        v.speed = 0.0
                        v.status = "STOPPED"
                        break

            # Advance along waypoints
            dist_step = v.speed * dt
            while dist_step > 0.0 and v.waypoint_idx < len(v.waypoints):
                tx, tz = v.waypoints[v.waypoint_idx]
                dx = tx - v.x
                dz = tz - v.z
                d = math.hypot(dx, dz)
                if d < 0.05:
                    v.waypoint_idx += 1
                    continue
                target_h = math.atan2(dx, dz)
                # Smooth heading interpolation
                diff = (target_h - v.heading + math.pi) % (2 * math.pi) - math.pi
                v.heading += diff * min(1.0, 10.0 * dt)
                if dist_step >= d:
                    v.x, v.z = tx, tz
                    dist_step -= d
                    v.waypoint_idx += 1
                else:
                    v.x += (dx / d) * dist_step
                    v.z += (dz / d) * dist_step
                    dist_step = 0.0

            # Track passed intersections
            v.in_intersection = False
            v.current_intersection = None
            for iid, (ix, iz) in INTERSECTIONS.items():
                if abs(v.x - ix) < INTERSECTION_HALF and abs(v.z - iz) < INTERSECTION_HALF:
                    v.in_intersection = True
                    v.current_intersection = iid
                    v.passed_intersections.add(iid)
                    break

            if v.waypoint_idx >= len(v.waypoints):
                v.completed = True
                if on_vehicle_completed:
                    on_vehicle_completed(v)
                self.completed_vehicles.append({
                    "id": v.id,
                    "vclass": v.vclass.value,
                    "approach": v.approach,
                    "travel_time": v.travel_time,
                    "ideal_travel_time": v.ideal_travel_time,
                    "delay": max(0.0, v.travel_time - v.ideal_travel_time),
                    "wait_time": v.wait_time,
                    "stops": v.stops,
                    "passed_intersections": sorted(v.passed_intersections),
                })
                if len(self.completed_vehicles) > 1000:
                    self.completed_vehicles = self.completed_vehicles[-1000:]
            else:
                alive.append(v)

        self.vehicles = alive
