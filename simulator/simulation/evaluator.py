# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Automated 4-mode experimental evaluation framework for TrafficSimulation."""
from __future__ import annotations

import csv
import json
import os
import random
import statistics
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from simulation.simulator import TrafficSimulator

EVALUATION_MODES = (
    "fixed",
    "independent_adaptive",
    "coordinated",
    "coordinated_emergency",
)

METRIC_KEYS = (
    "avg_delay",
    "avg_queue",
    "max_queue",
    "total_stops",
    "avg_travel_time",
    "ambulance_travel_time",
    "cross_traffic_delay",
    "emergency_clearance_time",
)


@dataclass
class ExperimentSpec:
    name: str
    scenario_id: str = "corridor_medium"
    num_junctions: int = 3
    spacing: float = 120.0
    duration_seconds: float = 30.0
    dt: float = 0.05
    custom_rates: Optional[Dict[str, Dict[str, float]]] = None
    inject_ambulance: bool = False
    ambulance_approach: str = "NORTH"
    ambulance_target_int: str = "INT_B"


def _compute_trial_metrics(sim: TrafficSimulator, mode_name: str, trial_seed: int, exp: ExperimentSpec) -> dict:
    summary = sim.last_summary or {}
    all_vehs = list(sim.vehicle_mgr.vehicles)
    completed = list(sim.vehicle_mgr.completed_vehicles)

    # Cross-traffic delay (EAST + WEST vehicles)
    cross_delays: List[float] = []
    for v in all_vehs:
        if v.approach in ("EAST", "WEST"):
            cross_delays.append(max(0.0, v.travel_time - v.ideal_travel_time))
    for c in completed:
        if c.get("approach") in ("EAST", "WEST"):
            cross_delays.append(float(c.get("delay", 0.0)))
    cross_traffic_delay = sum(cross_delays) / len(cross_delays) if cross_delays else 0.0

    # Ambulance travel time & emergency clearance time
    emg_travel_times: List[float] = [
        float(c["travel_time"]) for c in completed if c.get("vclass") == "EMERGENCY"
    ]
    emg_clearance_times: List[float] = [
        float(c["wait_time"]) for c in completed if c.get("vclass") == "EMERGENCY"
    ]
    for v in all_vehs:
        if v.is_emergency:
            emg_travel_times.append(float(v.travel_time))
            emg_clearance_times.append(float(v.wait_time))

    amb_tt = sum(emg_travel_times) / len(emg_travel_times) if emg_travel_times else 0.0
    emg_clr = sum(emg_clearance_times) / len(emg_clearance_times) if emg_clearance_times else 0.0

    # Verify intended control logic actually executed
    phases = [sig.phase_label for sig in sim.intersections.values()]
    if mode_name == "fixed":
        logic_ok = sim.signal_mode == "fixed" and not sim.emergency_preemption_enabled
    elif mode_name == "independent_adaptive":
        logic_ok = sim.signal_mode == "adaptive" and not sim.emergency_preemption_enabled
    elif mode_name == "coordinated":
        logic_ok = sim.signal_mode == "coordinated" and not sim.emergency_preemption_enabled
    else:
        logic_ok = sim.signal_mode == "coordinated" and sim.emergency_preemption_enabled

    return {
        "experiment": exp.name,
        "scenario_id": exp.scenario_id,
        "num_junctions": exp.num_junctions,
        "spacing": exp.spacing,
        "mode": mode_name,
        "seed": trial_seed,
        "sim_time": round(sim.sim_time, 2),
        "avg_delay": round(float(summary.get("avg_delay", 0.0)), 3),
        "avg_queue": round(float(summary.get("avg_queue", 0.0)), 3),
        "max_queue": int(summary.get("max_queue", 0)),
        "total_stops": int(summary.get("total_stops", 0)),
        "avg_travel_time": round(float(summary.get("avg_travel_time", 0.0)), 3),
        "ambulance_travel_time": round(amb_tt, 3),
        "cross_traffic_delay": round(cross_traffic_delay, 3),
        "emergency_clearance_time": round(emg_clr, 3),
        "total_completed": int(summary.get("total_completed", 0)),
        "logic_verified": bool(logic_ok),
        "sample_phases": phases,
    }


def run_single_trial(exp: ExperimentSpec, mode_name: str, trial_seed: int) -> dict:
    """Run one deterministic simulation trial for a given mode and seed."""
    from traffic.vehicle import TurnIntent

    if mode_name not in EVALUATION_MODES:
        raise ValueError(f"Unknown evaluation mode: {mode_name!r}")

    random.seed(trial_seed)
    with tempfile.TemporaryDirectory() as tmp:
        sim = TrafficSimulator(tmp)
        sim.configure_corridor(num_junctions=exp.num_junctions, spacing=exp.spacing)
        custom_cfg = {"rates": exp.custom_rates} if exp.custom_rates else None
        sim.load_scenario(exp.scenario_id, custom_config=custom_cfg)

        if mode_name == "fixed":
            sim.signal_mode = "fixed"
            sim.emergency_preemption_enabled = False
        elif mode_name == "independent_adaptive":
            sim.signal_mode = "adaptive"
            sim.emergency_preemption_enabled = False
        elif mode_name == "coordinated":
            sim.signal_mode = "coordinated"
            sim.emergency_preemption_enabled = False
        elif mode_name == "coordinated_emergency":
            sim.signal_mode = "coordinated"
            sim.emergency_preemption_enabled = True

        if exp.inject_ambulance:
            sim.vehicle_mgr.spawn_vehicle(
                exp.ambulance_approach,
                "Ambulance",
                TurnIntent.STRAIGHT,
                sim.sim_time,
                exp.ambulance_target_int,
                force=True,
            )

        steps = max(1, int(round(exp.duration_seconds / exp.dt)))
        for _ in range(steps):
            sim.step(exp.dt)

        return _compute_trial_metrics(sim, mode_name, trial_seed, exp)


def aggregate_trials(raw_rows: List[dict]) -> Dict[str, Dict[str, dict]]:
    """Compute mean and stdev across trials for each (experiment, mode)."""
    grouped: Dict[str, Dict[str, List[dict]]] = {}
    for row in raw_rows:
        grouped.setdefault(row["experiment"], {}).setdefault(row["mode"], []).append(row)

    summary: Dict[str, Dict[str, dict]] = {}
    for exp_name, mode_map in grouped.items():
        summary[exp_name] = {}
        for mode_name, rows in mode_map.items():
            stats: dict = {"trials": len(rows), "all_verified": all(r["logic_verified"] for r in rows)}
            for k in METRIC_KEYS:
                vals = [float(r[k]) for r in rows]
                mean_v = statistics.mean(vals)
                std_v = statistics.stdev(vals) if len(vals) >= 2 else 0.0
                stats[k] = {"mean": round(mean_v, 3), "std": round(std_v, 3)}
            summary[exp_name][mode_name] = stats
    return summary


def find_coordination_regressions(summary: Dict[str, Dict[str, dict]]) -> List[str]:
    """Honestly report cases where coordinated mode performed worse than fixed or adaptive."""
    notes: List[str] = []
    for exp_name, mode_map in summary.items():
        coord = mode_map.get("coordinated")
        fixed = mode_map.get("fixed")
        adap = mode_map.get("independent_adaptive")
        if not coord:
            continue
        if fixed and coord["cross_traffic_delay"]["mean"] > fixed["cross_traffic_delay"]["mean"]:
            notes.append(
                f"{exp_name}: Coordinated mode had higher cross_traffic_delay "
                f"({coord['cross_traffic_delay']['mean']:.2f}s) than Fixed ({fixed['cross_traffic_delay']['mean']:.2f}s)."
            )
        if adap and coord["avg_delay"]["mean"] > adap["avg_delay"]["mean"]:
            notes.append(
                f"{exp_name}: Coordinated mode had higher avg_delay "
                f"({coord['avg_delay']['mean']:.2f}s) than Independent Adaptive ({adap['avg_delay']['mean']:.2f}s)."
            )
    return notes


def _write_svg_chart(summary: Dict[str, Dict[str, dict]], out_path: str) -> None:
    """Generate a clean SVG comparison chart for avg_delay across experiments and modes."""
    experiments = list(summary.keys())
    colors = {
        "fixed": "#64748b",
        "independent_adaptive": "#0284c7",
        "coordinated": "#16a34a",
        "coordinated_emergency": "#ef4444",
    }
    width = max(560, 140 + len(experiments) * 200)
    height = 300
    max_val = max(
        [m["avg_delay"]["mean"] for exp in summary.values() for m in exp.values()] + [1.0]
    )

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#0f172a"/>',
        '<text x="20" y="28" fill="#f8fafc" font-family="sans-serif" font-size="15" font-weight="bold">Mean Vehicle Delay (s) by Control Mode</text>',
    ]
    base_y = 240
    chart_h = 170
    for e_idx, exp_name in enumerate(experiments):
        gx = 50 + e_idx * 190
        lines.append(f'<text x="{gx}" y="268" fill="#cbd5e1" font-family="sans-serif" font-size="11">{exp_name}</text>')
        for m_idx, mode_name in enumerate(EVALUATION_MODES):
            val = summary[exp_name].get(mode_name, {}).get("avg_delay", {}).get("mean", 0.0)
            bh = max(2.0, (val / max_val) * chart_h)
            bx = gx + m_idx * 34
            by = base_y - bh
            col = colors[mode_name]
            lines.append(f'<rect x="{bx}" y="{by:.1f}" width="28" height="{bh:.1f}" fill="{col}" rx="3"/>')
            lines.append(f'<text x="{bx + 14}" y="{by - 4:.1f}" text-anchor="middle" fill="#e2e8f0" font-family="sans-serif" font-size="9">{val:.1f}</text>')
    lines.append("</svg>")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def run_evaluation_suite(
    experiments: List[ExperimentSpec],
    output_dir: str,
    trials_per_mode: int = 2,
    base_seed: int = 2026,
) -> dict:
    """Run all experiments across all 4 modes under identical seeds and export CSV/JSON/SVG/MD."""
    os.makedirs(output_dir, exist_ok=True)
    raw_rows: List[dict] = []

    for exp in experiments:
        for t_idx in range(trials_per_mode):
            seed = base_seed + t_idx * 101
            for mode_name in EVALUATION_MODES:
                raw_rows.append(run_single_trial(exp, mode_name, seed))

    summary = aggregate_trials(raw_rows)
    regressions = find_coordination_regressions(summary)

    # 1. Export raw_trials.csv
    raw_csv_path = os.path.join(output_dir, "raw_trials.csv")
    if raw_rows:
        fieldnames = [k for k in raw_rows[0].keys() if k != "sample_phases"]
        with open(raw_csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in raw_rows:
                writer.writerow({k: r[k] for k in fieldnames})

    # 2. Export summary_stats.csv
    sum_csv_path = os.path.join(output_dir, "summary_stats.csv")
    with open(sum_csv_path, "w", newline="", encoding="utf-8") as f:
        cols = ["experiment", "mode", "trials"] + [f"{m}_{stat}" for m in METRIC_KEYS for stat in ("mean", "std")]
        writer = csv.DictWriter(f, fieldnames=cols)
        writer.writeheader()
        for exp_name, mode_map in summary.items():
            for mode_name, st in mode_map.items():
                row = {"experiment": exp_name, "mode": mode_name, "trials": st["trials"]}
                for m in METRIC_KEYS:
                    row[f"{m}_mean"] = st[m]["mean"]
                    row[f"{m}_std"] = st[m]["std"]
                writer.writerow(row)

    # 3. Export evaluation_results.json
    json_path = os.path.join(output_dir, "evaluation_results.json")
    payload = {
        "base_seed": base_seed,
        "trials_per_mode": trials_per_mode,
        "modes": list(EVALUATION_MODES),
        "summary": summary,
        "coordination_regressions": regressions,
        "raw_trials": raw_rows,
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    # 4. Export SVG comparison chart
    svg_path = os.path.join(output_dir, "comparison_chart.svg")
    _write_svg_chart(summary, svg_path)

    # 5. Export reproducible Markdown report
    md_path = os.path.join(output_dir, "evaluation_report.md")
    md_lines = [
        "# Urban Flow 4-Mode Experimental Evaluation Report",
        "",
        f"- **Base Seed**: `{base_seed}` (`trials_per_mode={trials_per_mode}`)",
        f"- **Modes**: {', '.join(EVALUATION_MODES)}",
        "",
        "## Comparison Summary (Mean ± Std)",
        "",
        "| Experiment | Mode | Avg Delay (s) | Avg Queue | Max Queue | Stops | Avg Travel (s) | Amb Travel (s) | Cross Delay (s) | Emg Clear (s) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for exp_name, mode_map in summary.items():
        for mode_name in EVALUATION_MODES:
            st = mode_map.get(mode_name)
            if not st:
                continue
            md_lines.append(
                f"| {exp_name} | {mode_name} | "
                f"{st['avg_delay']['mean']:.2f} ± {st['avg_delay']['std']:.2f} | "
                f"{st['avg_queue']['mean']:.2f} ± {st['avg_queue']['std']:.2f} | "
                f"{st['max_queue']['mean']:.1f} ± {st['max_queue']['std']:.1f} | "
                f"{st['total_stops']['mean']:.1f} ± {st['total_stops']['std']:.1f} | "
                f"{st['avg_travel_time']['mean']:.2f} ± {st['avg_travel_time']['std']:.2f} | "
                f"{st['ambulance_travel_time']['mean']:.2f} ± {st['ambulance_travel_time']['std']:.2f} | "
                f"{st['cross_traffic_delay']['mean']:.2f} ± {st['cross_traffic_delay']['std']:.2f} | "
                f"{st['emergency_clearance_time']['mean']:.2f} ± {st['emergency_clearance_time']['std']:.2f} |"
            )

    md_lines.extend(["", "## Cases Where Coordination Performed Worse", ""])
    if regressions:
        md_lines.extend([f"- {n}" for n in regressions])
    else:
        md_lines.append("- None observed in this run.")

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    return {
        "raw_csv_path": raw_csv_path,
        "summary_csv_path": sum_csv_path,
        "json_path": json_path,
        "svg_path": svg_path,
        "md_path": md_path,
        "summary": summary,
        "regressions": regressions,
        "raw_trials": raw_rows,
    }
