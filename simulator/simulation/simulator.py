# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Main TrafficSimulation orchestrator: fixed-timestep engine, replay buffer, event log, and controls."""
from __future__ import annotations
import os
import threading
import time
import datetime
from typing import Dict, List, Optional

from traffic.vehicle import TurnIntent
from traffic.vehicle_manager import VehicleManager
from traffic.route_manager import (
    INTERSECTIONS,
    CORRIDOR_ORDER,
    configure_corridor as _configure_corridor,
    get_corridor_config,
)
from traffic.collision_system import _approach_from_heading
from signals.traffic_light import CONFLICTS, IntersectionSignals
from simulation.bridge_contracts import (
    SCHEMA_VERSION,
    VALID_APPROACHES,
    VALID_CONTROL_ACTIONS,
    BoundedMessageQueue,
    BoundedMessageStore,
    validate_emergency_event,
    validate_platoon_event,
    validate_signal_decision,
)
from signals.fixed_controller import FixedController
from signals.adaptive_controller import AdaptiveController
from signals.coordinated_controller import CoordinatedController
from emergency.priority_controller import PriorityController
from simulation.metrics import MetricsTracker
from simulation.scenario_manager import SCENARIOS, generate_random_rates


class TrafficSimulator:
    def __init__(self, data_dir: str) -> None:
        self.lock = threading.RLock()
        self.data_dir = data_dir
        self.vehicle_mgr = VehicleManager()
        self.intersections: Dict[str, IntersectionSignals] = {
            iid: IntersectionSignals(iid) for iid in INTERSECTIONS
        }
        self.fixed_ctrl = FixedController()
        self.adaptive_ctrl = AdaptiveController()
        self.coord_ctrl = CoordinatedController()
        self.emergency_ctrl = PriorityController()
        self.metrics = MetricsTracker(os.path.join(data_dir, "results"))

        self.signal_mode: str = "fixed"  # fixed | adaptive | coordinated
        self.emergency_preemption_enabled: bool = True
        self.scenario: str = "normal_city"
        self.sim_time: float = 0.0
        self.speed_mult: float = 1.0
        self.paused: bool = False
        self.weather: str = "clear"  # clear | rain
        self.time_of_day: float = 13.5  # 0..24 hours

        self.event_log: List[dict] = []
        self.active_emergency_routes: List[dict] = []
        self.last_summary: dict = {}
        self.selected_junction: str = "INT_B"
        self.corridor_metadata: dict = {}
        self.bridge_dedup = BoundedMessageStore(max_size=512)
        self.bridge_platoon_queue = BoundedMessageQueue(max_size=256)
        self.bridge_decision_queue = BoundedMessageQueue(max_size=256)
        self.bridge_emergency_queue = BoundedMessageQueue(max_size=128)

        # Replay system
        self.replay_frames: List[dict] = []
        self.replay_mode: bool = False
        self.replay_idx: int = 0
        self._last_replay_t: float = -1.0
        self._last_metrics_t: float = -1.0
        self.cached_state_json: bytes = b"{}"

        self.load_scenario("normal_city")

    def log_event(self, message: str) -> None:
        mins = int(self.sim_time // 60)
        secs = int(self.sim_time % 60)
        ts = f"{mins:02d}:{secs:02d}"
        self.event_log.append({"t": ts, "msg": message})
        if len(self.event_log) > 80:
            self.event_log = self.event_log[-80:]

    def select_junction(self, int_id: str) -> dict:
        with self.lock:
            if int_id not in self.intersections:
                return {"ok": False, "msg": f"Unknown junction {int_id}"}
            self.selected_junction = int_id
            self.log_event(f"Selected junction: {int_id}")
            return {"ok": True, "selected_junction": self.selected_junction}

    def get_junction_states_v1(self) -> List[dict]:
        """Return versioned JunctionState (v1.0.0) snapshots for all active junctions."""
        with self.lock:
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
            queues, _, _ = self.metrics.compute_approach_stats(self.vehicle_mgr.vehicles)
            counts = {iid: {a: 0 for a in VALID_APPROACHES} for iid in self.intersections}
            speeds_sum = {iid: {a: 0.0 for a in VALID_APPROACHES} for iid in self.intersections}

            for v in self.vehicle_mgr.vehicles:
                if v.completed:
                    continue
                iid = v.current_intersection
                if iid not in counts:
                    # Attribute to nearest intersection if within 95m
                    best_id = None
                    best_d = 95.0
                    for cand_id, (ix, iz) in INTERSECTIONS.items():
                        d = math.hypot(v.x - ix, v.z - iz)
                        if d < best_d:
                            best_d = d
                            best_id = cand_id
                    iid = best_id
                if iid in counts:
                    app = _approach_from_heading(v.heading)
                    counts[iid][app] += 1
                    speeds_sum[iid][app] += v.speed

            out: List[dict] = []
            for iid, sig in self.intersections.items():
                avg_spd = {
                    a: round(speeds_sum[iid][a] / counts[iid][a], 2) if counts[iid][a] > 0 else 0.0
                    for a in VALID_APPROACHES
                }
                out.append({
                    "schema_version": SCHEMA_VERSION,
                    "junction_id": iid,
                    "timestamp": now_iso,
                    "vehicle_counts_by_approach": counts[iid],
                    "queue_lengths_by_approach": queues.get(iid, {a: 0 for a in VALID_APPROACHES}),
                    "average_speed_by_approach": avg_spd,
                    "current_signal_phase": sig.phase_label,
                    "remaining_phase_time": round(max(0.0, sig.remaining), 2),
                })
            return out

    def apply_safe_signal_decision(self, payload: dict, now_epoch: Optional[float] = None) -> tuple[int, dict]:
        """Validate, deduplicate, and safety-check an external SignalDecision before applying."""
        with self.lock:
            now = time.time() if now_epoch is None else now_epoch
            ok, err = validate_signal_decision(payload, self.intersections.keys(), now_epoch=now)
            if not ok:
                return 400, {"ok": False, "msg": err}

            mid = str(payload["message_id"]).strip()
            if not self.bridge_dedup.check_and_record(mid):
                return 409, {"ok": False, "msg": f"Duplicate message_id rejected: {mid}"}

            iid = payload["junction_id"]
            app = str(payload["approach"]).upper()
            phase = str(payload["proposed_phase"]).upper()
            dur = float(payload["proposed_green_duration"])
            sig = self.intersections[iid]

            if sig.emergency_active and phase != "EMERGENCY_GREEN":
                return 422, {"ok": False, "msg": f"Rejected: active emergency preemption at {iid}"}

            if phase in ("GREEN", "EMERGENCY_GREEN"):
                mov_key = f"{app}_THRU"
                conflicts = [
                    c for c in CONFLICTS.get(mov_key, set())
                    if sig.states.get(c) in ("GREEN", "YELLOW")
                ]
                if conflicts:
                    return 422, {
                        "ok": False,
                        "msg": f"Unsafe signal transition at {iid}: {mov_key} conflicts with active {', '.join(sorted(conflicts))}",
                    }

            if phase == "GREEN":
                sig.set_approach_green(app)
            elif phase == "EMERGENCY_GREEN":
                sig.emergency_active = True
                sig.set_approach_emergency_green(app)
            elif phase == "YELLOW":
                sig.set_approach_yellow(app)
            else:
                sig.set_all_red()
                sig.phase_label = "ALL RED CLEARANCE"

            sig.manual_override = True
            sig.remaining = dur
            self.bridge_decision_queue.push(payload)
            self.log_event(f"Bridge signal decision applied: {iid} {app} -> {phase} ({payload['decision_reason']})")
            return 200, {"ok": True, "junction_id": iid, "phase": sig.phase_label, "remaining": sig.remaining}

    def receive_platoon_event(self, payload: dict, now_epoch: Optional[float] = None) -> tuple[int, dict]:
        with self.lock:
            now = time.time() if now_epoch is None else now_epoch
            ok, err = validate_platoon_event(payload, self.intersections.keys(), now_epoch=now)
            if not ok:
                return 400, {"ok": False, "msg": err}
            mid = str(payload["message_id"]).strip()
            if not self.bridge_dedup.check_and_record(mid):
                return 409, {"ok": False, "msg": f"Duplicate message_id rejected: {mid}"}
            qlen = self.bridge_platoon_queue.push(payload)
            self.log_event(f"Platoon event queued: {payload['source_junction']} -> {payload['destination_junction']}")
            return 200, {"ok": True, "queued": qlen}

    def receive_emergency_event(self, payload: dict, now_epoch: Optional[float] = None) -> tuple[int, dict]:
        with self.lock:
            now = time.time() if now_epoch is None else now_epoch
            ok, err = validate_emergency_event(payload, self.intersections.keys(), now_epoch=now)
            if not ok:
                return 400, {"ok": False, "msg": err}
            mid = str(payload["message_id"]).strip()
            if not self.bridge_dedup.check_and_record(mid):
                return 409, {"ok": False, "msg": f"Duplicate message_id rejected: {mid}"}
            qlen = self.bridge_emergency_queue.push(payload)
            spawned_id = None
            if payload["confirmation_status"] == "CONFIRMED":
                v = self.vehicle_mgr.spawn_vehicle(
                    str(payload["approach"]).upper(),
                    payload["vehicle_type"],
                    TurnIntent.STRAIGHT,
                    self.sim_time,
                    payload["source_junction"],
                    force=True,
                )
                if v:
                    spawned_id = v.id
            self.log_event(f"Bridge emergency event ({payload['confirmation_status']}): {payload['vehicle_type']} at {payload['source_junction']}")
            return 200, {"ok": True, "queued": qlen, "spawned_vehicle_id": spawned_id}

    def control_lifecycle(self, action: str) -> tuple[int, dict]:
        act = str(action or "").strip().lower()
        if act not in VALID_CONTROL_ACTIONS:
            return 400, {"ok": False, "msg": f"Invalid control action: {action}"}
        with self.lock:
            if act in ("start", "resume"):
                self.paused = False
            elif act == "pause":
                self.paused = True
            elif act == "stop":
                self.paused = True
                self.load_scenario(self.scenario)
            self.log_event(f"Bridge lifecycle control: {act.upper()}")
            return 200, {"ok": True, "action": act, "paused": self.paused, "sim_time": round(self.sim_time, 2)}

    def configure_corridor(
        self,
        num_junctions: int = 4,
        spacing: float = 120.0,
        custom_positions: Optional[dict] = None,
        metadata: Optional[dict] = None,
        safe_guard: bool = False,
    ) -> dict:
        """Reconfigure the corridor for 3 or 4 consecutive junctions and reset controllers cleanly."""
        with self.lock:
            if safe_guard and self.sim_time > 0.0 and not self.paused:
                return {
                    "ok": False,
                    "conflict": True,
                    "msg": "Simulation is running. Pause or pass force=true to safely reset and apply the new corridor.",
                }
            cfg = _configure_corridor(num_junctions=num_junctions, spacing=spacing, custom_positions=custom_positions)
            self.intersections = {iid: IntersectionSignals(iid) for iid in CORRIDOR_ORDER}
            if self.selected_junction not in self.intersections:
                self.selected_junction = CORRIDOR_ORDER[min(1, len(CORRIDOR_ORDER) - 1)]
            self.corridor_metadata = dict(metadata) if isinstance(metadata, dict) else {}
            self.load_scenario(self.scenario)
            self.log_event(f"Corridor configured: {len(CORRIDOR_ORDER)} junctions ({' -> '.join(CORRIDOR_ORDER)})")
            return {"ok": True, "corridor": cfg, "selected_junction": self.selected_junction}

    def load_scenario(self, scenario_id: str, custom_config: Optional[dict] = None) -> dict:
        with self.lock:
            if custom_config and ("num_junctions" in custom_config or "spacing" in custom_config):
                _configure_corridor(
                    num_junctions=custom_config.get("num_junctions", len(CORRIDOR_ORDER)),
                    spacing=custom_config.get("spacing", 120.0),
                    custom_positions=custom_config.get("custom_positions"),
                )
                self.intersections = {iid: IntersectionSignals(iid) for iid in CORRIDOR_ORDER}

            sc = SCENARIOS.get(scenario_id, SCENARIOS["normal_city"])
            self.scenario = scenario_id if scenario_id in SCENARIOS else "normal_city"
            self.sim_time = 0.0
            self.replay_mode = False
            self.replay_frames.clear()
            self._last_replay_t = -1.0
            self.event_log.clear()
            self.vehicle_mgr.reset()
            self.fixed_ctrl.reset(CORRIDOR_ORDER)
            self.adaptive_ctrl.reset()
            self.coord_ctrl.reset()
            self.emergency_ctrl.reset()
            self.metrics.reset()

            for idx, (iid, sig) in enumerate(self.intersections.items()):
                sig.manual_override = False
                sig.emergency_active = False
                sig.emergency_banner = None
                init_app = ("NORTH", "EAST", "SOUTH", "WEST")[idx % 4]
                sig.set_approach_green(init_app)

            self.signal_mode = sc.get("signal_mode", "fixed")
            if self.signal_mode == "adaptive":
                self.signal_mode = "fixed"

            if custom_config:
                if custom_config.get("signal_mode") in ("fixed", "coordinated"):
                    self.signal_mode = custom_config["signal_mode"]
                if "rates" in custom_config:
                    self.vehicle_mgr.generator.set_rates(custom_config["rates"])
                if "junction_rates" in custom_config:
                    self.vehicle_mgr.generator.set_all_junction_rates(custom_config["junction_rates"])
                if custom_config.get("emergency"):
                    emg = custom_config["emergency"]
                    count = max(1, min(6, int(emg.get("count", 1))))
                    subtype = emg.get("subtype", "Ambulance")
                    direction = emg.get("direction", "SOUTH")
                    for i in range(count):
                        self.vehicle_mgr.spawn_vehicle(direction, subtype, TurnIntent.STRAIGHT, self.sim_time, "INT_B", force=True)
            else:
                if sc.get("random"):
                    self.vehicle_mgr.generator.set_rates(generate_random_rates())
                elif "rates" in sc:
                    self.vehicle_mgr.generator.set_rates(sc["rates"])
                elif "preset" in sc:
                    self.vehicle_mgr.generator.apply_preset(sc["preset"])
                if "junction_rates" in sc:
                    self.vehicle_mgr.generator.set_all_junction_rates(sc["junction_rates"])

                if sc.get("initial_ew_green"):
                    for sig in self.intersections.values():
                        sig.set_approach_green("EAST")

                if sc.get("initial_south_cutoff"):
                    self.intersections["INT_B"].set_approach_green("SOUTH")
                    self.fixed_ctrl._phase_idx = 6  # SOUTH_GREEN
                    self.fixed_ctrl._timer = max(0.0, self.fixed_ctrl.ns_green - 0.8)  # ~0.8s left before YELLOW -> RED

                # Pre-populate a rich, visible fleet of Cars, Bikes, Scooters, Buses, Trucks & Ambulances right around INT_B
                no_emg = bool(sc.get("no_starter_emergency"))
                starter_subtypes = [
                    ("Sedan", TurnIntent.STRAIGHT),
                    ("City Bus", TurnIntent.STRAIGHT),
                    ("Scooter", TurnIntent.RIGHT),
                    ("Taxi", TurnIntent.STRAIGHT),
                    ("Truck", TurnIntent.STRAIGHT),
                    ("Motorcycle", TurnIntent.LEFT),
                    ("SUV", TurnIntent.STRAIGHT),
                    ("Sedan" if no_emg else "Ambulance", TurnIntent.STRAIGHT),
                    ("School Bus", TurnIntent.STRAIGHT),
                    ("Sports Bike", TurnIntent.RIGHT),
                    ("Delivery Truck", TurnIntent.STRAIGHT),
                    ("Hatchback", TurnIntent.LEFT),
                ]
                for app in ("NORTH", "SOUTH", "EAST", "WEST"):
                    lane_cursor = {0: 26.0, 1: 26.0, 2: 26.0}
                    for stype, tint in starter_subtypes:
                        # Place vehicles along the approach approaching INT_B with guaranteed bumper-to-bumper clearance
                        v = self.vehicle_mgr.spawn_vehicle(
                            app, stype, tint, self.sim_time, "INT_B", force=True, start_at_corridor_entry=False
                        )
                        if v:
                            lane_off = [2.25, 5.75, 9.25][v.lane]
                            dist_from_center = lane_cursor[v.lane] + 0.5 * v.length
                            lane_cursor[v.lane] = dist_from_center + 0.5 * v.length + 5.0
                            v.speed = min(v.speed, 5.0)
                            if app == "NORTH":
                                v.x, v.z = lane_off, -dist_from_center
                            elif app == "SOUTH":
                                v.x, v.z = -lane_off, dist_from_center
                            elif app == "WEST":
                                v.x, v.z = -dist_from_center, -lane_off
                            else:  # EAST
                                v.x, v.z = dist_from_center, lane_off

                for em in sc.get("spawn_emergency", []):
                    ev = self.vehicle_mgr.spawn_vehicle(
                        em["approach"],
                        em["subtype"],
                        TurnIntent(em.get("turn", "STRAIGHT")),
                        self.sim_time,
                        em.get("target_int", "INT_B"),
                        force=True,
                    )
                    if ev and "dist" in em:
                        d = float(em["dist"])
                        lane_off = [2.25, 5.75, 9.25][ev.lane]
                        app = em["approach"]
                        if app == "NORTH":
                            ev.x, ev.z = lane_off, -d
                        elif app == "SOUTH":
                            ev.x, ev.z = -lane_off, d
                        elif app == "WEST":
                            ev.x, ev.z = -d, -lane_off
                        else:
                            ev.x, ev.z = d, lane_off

            self.log_event(f"Scenario loaded: {sc['name']} ({self.signal_mode.upper()} mode)")
            return {"ok": True, "scenario": self.scenario, "signal_mode": self.signal_mode}

    def step(self, real_dt: float) -> None:
        with self.lock:
            if self.replay_mode:
                if not self.paused and self.replay_frames:
                    step_inc = max(1, int(round(self.speed_mult)))
                    self.replay_idx = (self.replay_idx + step_inc) % len(self.replay_frames)
                return

            if self.paused:
                return

            sim_dt = min(0.05, real_dt) * self.speed_mult
            # Sub-step for stability at high speed multipliers (5x, 10x)
            substeps = max(1, int(math.ceil(sim_dt / 0.04))) if sim_dt > 0.04 else 1
            sub_dt = sim_dt / substeps

            for _ in range(substeps):
                self.sim_time += sub_dt
                queues, pressure, _ = self.metrics.compute_approach_stats(self.vehicle_mgr.vehicles)

                # 1. Emergency preemption (when enabled)
                if self.emergency_preemption_enabled:
                    self.active_emergency_routes = self.emergency_ctrl.step(
                        self.sim_time,
                        self.vehicle_mgr.vehicles,
                        self.intersections,
                        queues,
                        self.log_event,
                    )
                else:
                    self.active_emergency_routes = []
                    for sig in self.intersections.values():
                        sig.emergency_active = False
                        sig.emergency_banner = None

                # 2. Signal controller
                if self.signal_mode == "fixed":
                    self.fixed_ctrl.step(sub_dt, self.intersections)
                elif self.signal_mode == "adaptive":
                    self.adaptive_ctrl.step(sub_dt, self.intersections, pressure)
                elif self.signal_mode == "coordinated":
                    self.coord_ctrl.step(sub_dt, self.intersections)

                # 3. Vehicles
                sig_states = {iid: sig.states for iid, sig in self.intersections.items()}
                self.vehicle_mgr.step(sub_dt, self.sim_time, sig_states)

            # 4. Metrics (4 Hz) & replay snapshot (2 Hz)
            if self.sim_time - self._last_metrics_t >= 0.25 or not self.last_summary:
                self._last_metrics_t = self.sim_time
                self.last_summary = self.metrics.snapshot(
                    self.sim_time,
                    self.vehicle_mgr.vehicles,
                    self.vehicle_mgr.completed_vehicles,
                    self.scenario,
                    self.signal_mode,
                )

            if self.sim_time - self._last_replay_t >= 0.5:
                self._last_replay_t = self.sim_time
                self.replay_frames.append({
                    "sim_time": round(self.sim_time, 2),
                    "vehicles": [v.to_dict() for v in self.vehicle_mgr.vehicles],
                    "signals": {iid: sig.to_dict() for iid, sig in self.intersections.items()},
                    "emergency_routes": list(self.active_emergency_routes),
                    "metrics": self.last_summary,
                })
                if len(self.replay_frames) > 300:
                    self.replay_frames = self.replay_frames[-300:]

            import json
            self.cached_state_json = json.dumps(self.get_state()).encode("utf-8")

    def get_state(self) -> dict:
        with self.lock:
            if self.replay_mode and self.replay_frames:
                frame = self.replay_frames[self.replay_idx % len(self.replay_frames)]
                return {
                    "sim_time": frame["sim_time"],
                    "paused": self.paused,
                    "speed_mult": self.speed_mult,
                    "signal_mode": self.signal_mode,
                    "scenario": self.scenario,
                    "weather": self.weather,
                    "time_of_day": self.time_of_day,
                    "replay_mode": True,
                    "replay_idx": self.replay_idx,
                    "replay_total": len(self.replay_frames),
                    "corridor": get_corridor_config(),
                    "corridor_metadata": self.corridor_metadata,
                    "selected_junction": self.selected_junction,
                    "vehicles": frame["vehicles"],
                    "signals": frame["signals"],
                    "emergency_routes": frame["emergency_routes"],
                    "metrics": frame["metrics"],
                    "generator": self.vehicle_mgr.generator.to_dict(),
                    "event_log": self.event_log[-25:],
                    "comparison": self.metrics.comparison.get(self.scenario, {}),
                    "controllers": {
                        "fixed": self.fixed_ctrl.to_dict(),
                        "adaptive": self.adaptive_ctrl.to_dict(),
                        "coordinated": self.coord_ctrl.to_dict(),
                    },
                }

            return {
                "sim_time": round(self.sim_time, 2),
                "paused": self.paused,
                "speed_mult": self.speed_mult,
                "signal_mode": self.signal_mode,
                "scenario": self.scenario,
                "weather": self.weather,
                "time_of_day": self.time_of_day,
                "replay_mode": False,
                "replay_idx": 0,
                "replay_total": len(self.replay_frames),
                "corridor": get_corridor_config(),
                "corridor_metadata": self.corridor_metadata,
                "selected_junction": self.selected_junction,
                "vehicles": [v.to_dict() for v in self.vehicle_mgr.vehicles],
                "signals": {iid: sig.to_dict() for iid, sig in self.intersections.items()},
                "emergency_routes": self.active_emergency_routes,
                "metrics": self.last_summary,
                "generator": self.vehicle_mgr.generator.to_dict(),
                "event_log": self.event_log[-25:],
                "comparison": self.metrics.comparison.get(self.scenario, {}),
                "controllers": {
                    "fixed": self.fixed_ctrl.to_dict(),
                    "adaptive": self.adaptive_ctrl.to_dict(),
                    "coordinated": self.coord_ctrl.to_dict(),
                },
            }


import math
