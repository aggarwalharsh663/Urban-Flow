# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Real-time traffic performance metrics, CSV/JSON export, and strategy comparison."""
from __future__ import annotations
import csv
import json
import os
from typing import Dict, List
from traffic.vehicle import Vehicle, VehicleClass
from traffic.route_manager import INTERSECTIONS, nearest_intersection_ahead
from traffic.collision_system import _approach_from_heading


class MetricsTracker:
    def __init__(self, results_dir: str) -> None:
        self.results_dir = results_dir
        os.makedirs(self.results_dir, exist_ok=True)
        self.reset()
        # Strategy comparison history keyed by scenario -> mode
        self.comparison: Dict[str, Dict[str, dict]] = {}

    def reset(self) -> None:
        self.max_delay: float = 0.0
        self.max_queue: int = 0
        self.queue_samples: List[int] = []
        self.csv_rows: List[dict] = []
        self._last_sample_t: float = -1.0

    def compute_approach_stats(self, vehicles: List[Vehicle]) -> tuple[Dict[str, Dict[str, int]], Dict[str, Dict[str, float]], Dict[str, int]]:
        """Return (queues_by_int_dir, pressure_by_int_dir, global_dir_counts)."""
        queues: Dict[str, Dict[str, int]] = {
            iid: {"NORTH": 0, "SOUTH": 0, "EAST": 0, "WEST": 0} for iid in INTERSECTIONS
        }
        pressure: Dict[str, Dict[str, float]] = {
            iid: {"NORTH": 0.0, "SOUTH": 0.0, "EAST": 0.0, "WEST": 0.0} for iid in INTERSECTIONS
        }
        dir_counts: Dict[str, int] = {"NORTH": 0, "SOUTH": 0, "EAST": 0, "WEST": 0}

        for v in vehicles:
            if v.approach in dir_counts:
                dir_counts[v.approach] += 1
            iid, dist = nearest_intersection_ahead(v.x, v.z, v.heading)
            if iid is not None and 0.0 < dist < 90.0:
                app = _approach_from_heading(v.heading)
                if v.speed < 1.2:
                    queues[iid][app] += 1
                    pressure[iid][app] += 1.5 + min(10.0, v.wait_time * 0.25)
                else:
                    pressure[iid][app] += 0.4
        return queues, pressure, dir_counts

    def snapshot(
        self,
        sim_time: float,
        vehicles: List[Vehicle],
        completed: List[dict],
        scenario: str,
        signal_mode: str,
    ) -> dict:
        queues, pressure, dir_counts = self.compute_approach_stats(vehicles)

        # Counts by class
        counts = {"CAR": 0, "BIKE": 0, "TRUCK": 0, "BUS": 0, "EMERGENCY": 0}
        stopped_now = 0
        active_stops = 0
        wait_by_class: Dict[str, List[float]] = {c: [] for c in counts}

        for v in vehicles:
            c = v.vclass.value
            counts[c] = counts.get(c, 0) + 1
            if v.speed < 0.5:
                stopped_now += 1
            active_stops += v.stops
            wait_by_class[c].append(v.wait_time)

        delays = [max(0.0, v.travel_time - v.ideal_travel_time) for v in vehicles] + [c["delay"] for c in completed]
        avg_delay = sum(delays) / len(delays) if delays else 0.0
        cur_max_d = max(delays) if delays else 0.0
        self.max_delay = max(self.max_delay, cur_max_d)

        total_stops = active_stops + sum(c["stops"] for c in completed)

        # Queue stats across all approaches
        all_q_vals = [q for dmap in queues.values() for q in dmap.values()]
        total_q = sum(all_q_vals)
        max_q_now = max(all_q_vals) if all_q_vals else 0
        self.max_queue = max(self.max_queue, max_q_now)
        self.queue_samples.append(max_q_now)
        if len(self.queue_samples) > 600:
            self.queue_samples = self.queue_samples[-600:]
        avg_queue = sum(self.queue_samples) / len(self.queue_samples) if self.queue_samples else 0.0

        # Throughput (vehicles/hour)
        throughput = (len(completed) / max(sim_time, 1.0)) * 3600.0 if sim_time > 2.0 else 0.0

        # Travel time & waiting time by class
        for c in completed:
            wait_by_class.setdefault(c["vclass"], []).append(c["wait_time"])
        avg_wait_by_class = {
            k: round(sum(vals) / len(vals), 1) if vals else 0.0
            for k, vals in wait_by_class.items()
        }

        travel_times = [c["travel_time"] for c in completed]
        avg_travel_time = sum(travel_times) / len(travel_times) if travel_times else 0.0

        # Emergency vs normal
        emg_times = [c["travel_time"] for c in completed if c["vclass"] == "EMERGENCY"]
        normal_times = [c["travel_time"] for c in completed if c["vclass"] != "EMERGENCY"]
        emg_avg = sum(emg_times) / len(emg_times) if emg_times else 0.0
        norm_avg = sum(normal_times) / len(normal_times) if normal_times else 0.0

        # Sample CSV row every 1.0 sim second
        if sim_time - self._last_sample_t >= 1.0 and vehicles:
            self._last_sample_t = sim_time
            for v in vehicles[:25]:
                self.csv_rows.append({
                    "timestamp": round(sim_time, 2),
                    "direction": v.approach,
                    "vehicle_type": v.vclass.value,
                    "vehicle_id": v.id,
                    "speed": round(v.speed * 3.6, 1),
                    "delay": round(max(0.0, v.travel_time - v.ideal_travel_time), 2),
                    "queue_length": queues.get("INT_B", {}).get(v.approach, 0),
                    "stops": v.stops,
                })
            if len(self.csv_rows) > 5000:
                self.csv_rows = self.csv_rows[-5000:]

        summary = {
            "total_active": len(vehicles),
            "total_completed": len(completed),
            "total_vehicles": len(vehicles) + len(completed),
            "counts": counts,
            "dir_counts": dir_counts,
            "stopped_now": stopped_now,
            "total_stops": total_stops,
            "avg_delay": round(avg_delay, 2),
            "max_delay": round(self.max_delay, 2),
            "avg_queue": round(avg_queue, 1),
            "max_queue": self.max_queue,
            "current_queue": total_q,
            "queues_by_int": queues,
            "throughput": round(throughput, 1),
            "density": round(len(vehicles) / 1.2, 1),  # vehicles per corridor km
            "avg_travel_time": round(avg_travel_time, 1),
            "avg_wait_by_class": avg_wait_by_class,
            "emergency_travel_time": round(emg_avg, 1),
            "normal_travel_time": round(norm_avg, 1),
        }

        # Record in strategy comparison table
        self.comparison.setdefault(scenario, {})[signal_mode] = {
            "avg_delay": summary["avg_delay"],
            "avg_queue": summary["avg_queue"],
            "stops": summary["total_stops"],
            "throughput": summary["throughput"],
        }
        return summary

    def export_results(self, scenario: str, signal_mode: str, summary: dict) -> dict:
        csv_path = os.path.join(self.results_dir, "results.csv")
        json_path = os.path.join(self.results_dir, "results.json")

        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["timestamp", "direction", "vehicle_type", "vehicle_id", "speed", "delay", "queue_length", "stops"],
            )
            writer.writeheader()
            writer.writerows(self.csv_rows)

        payload = {
            "scenario": scenario,
            "signal_mode": signal_mode,
            "total_vehicles": summary.get("total_vehicles", 0),
            "average_delay": summary.get("avg_delay", 0.0),
            "max_delay": summary.get("max_delay", 0.0),
            "average_queue": summary.get("avg_queue", 0.0),
            "max_queue": summary.get("max_queue", 0),
            "vehicle_stops": summary.get("total_stops", 0),
            "throughput": summary.get("throughput", 0.0),
            "emergency_response_time": summary.get("emergency_travel_time", 0.0),
            "avg_wait_by_class": summary.get("avg_wait_by_class", {}),
        }
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

        return {"csv_path": csv_path, "json_path": json_path, "summary": payload}
