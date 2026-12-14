# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Standalone traffic analytics dashboard helper for reading exported results."""
from __future__ import annotations
import json
import os
from typing import Optional


def load_latest_summary(results_dir: str) -> Optional[dict]:
    json_path = os.path.join(results_dir, "results.json")
    if not os.path.exists(json_path):
        return None
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)


def format_text_report(summary: dict) -> str:
    if not summary:
        return "No simulation results exported yet."
    lines = [
        "=== TRAFFIC COMMAND: Urban Flow — Results Report ===",
        f"Scenario       : {summary.get('scenario')}",
        f"Signal Mode    : {summary.get('signal_mode')}",
        f"Total Vehicles : {summary.get('total_vehicles')}",
        f"Avg Delay (s)  : {summary.get('average_delay')}",
        f"Max Delay (s)  : {summary.get('max_delay')}",
        f"Avg Queue      : {summary.get('average_queue')}",
        f"Max Queue      : {summary.get('max_queue')}",
        f"Vehicle Stops  : {summary.get('vehicle_stops')}",
        f"Throughput/hr  : {summary.get('throughput')}",
        f"Emergency Resp : {summary.get('emergency_response_time')}s",
    ]
    return "\n".join(lines)
