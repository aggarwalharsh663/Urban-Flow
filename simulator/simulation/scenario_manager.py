# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Predefined traffic scenarios and custom scenario builder support."""
from __future__ import annotations
import random
from typing import Dict
from traffic.vehicle import TurnIntent

SCENARIOS: Dict[str, dict] = {
    "normal_city": {
        "name": "Normal City Traffic",
        "description": "Balanced urban traffic across all four approaches.",
        "signal_mode": "fixed",
        "preset": "normal",
    },
    "heavy_cross": {
        "name": "Heavy Cross Traffic",
        "description": "Extreme East-West cross traffic (E=70, W=65) vs light North-South (N=20, S=18).",
        "signal_mode": "fixed",
        "rates": {
            "NORTH": {"CAR": 12, "BIKE": 5, "BUS": 1, "TRUCK": 2, "EMERGENCY": 0},
            "SOUTH": {"CAR": 10, "BIKE": 5, "BUS": 1, "TRUCK": 2, "EMERGENCY": 0},
            "EAST":  {"CAR": 42, "BIKE": 16, "BUS": 4, "TRUCK": 8, "EMERGENCY": 0.5},
            "WEST":  {"CAR": 38, "BIKE": 15, "BUS": 4, "TRUCK": 8, "EMERGENCY": 0.5},
        },
    },
    "morning_rush": {
        "name": "Morning Rush Hour",
        "description": "Heavy inbound commuter surge from North & West.",
        "signal_mode": "fixed",
        "rates": {
            "NORTH": {"CAR": 65, "BIKE": 28, "BUS": 8, "TRUCK": 6, "EMERGENCY": 1},
            "SOUTH": {"CAR": 18, "BIKE": 10, "BUS": 2, "TRUCK": 4, "EMERGENCY": 0},
            "EAST":  {"CAR": 22, "BIKE": 12, "BUS": 2, "TRUCK": 5, "EMERGENCY": 0},
            "WEST":  {"CAR": 52, "BIKE": 22, "BUS": 5, "TRUCK": 6, "EMERGENCY": 1},
        },
    },
    "evening_rush": {
        "name": "Evening Rush Hour",
        "description": "Reverse-commute congestion from South & East.",
        "signal_mode": "coordinated",
        "rates": {
            "NORTH": {"CAR": 20, "BIKE": 10, "BUS": 2, "TRUCK": 4, "EMERGENCY": 0},
            "SOUTH": {"CAR": 68, "BIKE": 30, "BUS": 8, "TRUCK": 7, "EMERGENCY": 1},
            "EAST":  {"CAR": 55, "BIKE": 24, "BUS": 5, "TRUCK": 8, "EMERGENCY": 1},
            "WEST":  {"CAR": 20, "BIKE": 10, "BUS": 2, "TRUCK": 4, "EMERGENCY": 0},
        },
    },
    "ambulance_red": {
        "name": "Ambulance at Red Signal",
        "description": "An ambulance approaches South leg against a red light and requests emergency preemption.",
        "signal_mode": "fixed",
        "preset": "normal",
        "initial_ew_green": True,
        "spawn_emergency": [
            {"approach": "SOUTH", "subtype": "Ambulance", "turn": "STRAIGHT", "target_int": "INT_B"},
        ],
    },
    "two_ambulances": {
        "name": "Two Ambulances Conflict",
        "description": "Two ambulances approach from conflicting directions (South & East). Priority controller resolves safely.",
        "signal_mode": "fixed",
        "preset": "normal",
        "spawn_emergency": [
            {"approach": "SOUTH", "subtype": "Ambulance", "turn": "STRAIGHT", "target_int": "INT_B"},
            {"approach": "EAST",  "subtype": "Ambulance", "turn": "STRAIGHT", "target_int": "INT_B"},
        ],
    },
    "ambulance_green_cutoff": {
        "name": "Green-to-Red Queue + Ambulance",
        "description": "South signal turns Green -> Red while heavy traffic remains on South as an ambulance approaches, with active traffic on all 4 sides.",
        "signal_mode": "fixed",
        "no_starter_emergency": True,
        "initial_south_cutoff": True,
        "rates": {
            "NORTH": {"CAR": 35, "BIKE": 16, "BUS": 3, "TRUCK": 5, "EMERGENCY": 0},
            "SOUTH": {"CAR": 65, "BIKE": 28, "BUS": 6, "TRUCK": 9, "EMERGENCY": 0},
            "EAST":  {"CAR": 38, "BIKE": 16, "BUS": 3, "TRUCK": 5, "EMERGENCY": 0},
            "WEST":  {"CAR": 36, "BIKE": 15, "BUS": 3, "TRUCK": 5, "EMERGENCY": 0},
        },
        "spawn_emergency": [
            {"approach": "SOUTH", "subtype": "Ambulance", "turn": "STRAIGHT", "target_int": "INT_B", "dist": 106.0},
        ],
    },
    "traffic_jam": {
        "name": "Traffic Jam (Gridlock)",
        "description": "Extreme traffic demand across all approaches testing anti-gridlock & adaptive recovery.",
        "signal_mode": "fixed",
        "preset": "extreme",
    },
    "random_traffic": {
        "name": "Random Traffic",
        "description": "Randomized demand across all vehicle classes and directions.",
        "signal_mode": "fixed",
        "random": True,
    },
    "corridor_low": {
        "name": "Corridor Low Traffic",
        "description": "Light multi-junction corridor demand across 3-4 junctions.",
        "signal_mode": "fixed",
        "preset": "low",
        "junction_rates": {
            "INT_A": {
                "EAST": {"CAR": 8, "BIKE": 4, "BUS": 1, "TRUCK": 1, "EMERGENCY": 0},
                "WEST": {"CAR": 8, "BIKE": 4, "BUS": 1, "TRUCK": 1, "EMERGENCY": 0},
            },
            "INT_B": {
                "EAST": {"CAR": 12, "BIKE": 6, "BUS": 1, "TRUCK": 2, "EMERGENCY": 0},
                "WEST": {"CAR": 10, "BIKE": 5, "BUS": 1, "TRUCK": 2, "EMERGENCY": 0},
            },
            "INT_C": {
                "EAST": {"CAR": 6, "BIKE": 3, "BUS": 0, "TRUCK": 1, "EMERGENCY": 0},
                "WEST": {"CAR": 6, "BIKE": 3, "BUS": 0, "TRUCK": 1, "EMERGENCY": 0},
            },
            "INT_D": {
                "EAST": {"CAR": 8, "BIKE": 4, "BUS": 1, "TRUCK": 1, "EMERGENCY": 0},
                "WEST": {"CAR": 8, "BIKE": 4, "BUS": 1, "TRUCK": 1, "EMERGENCY": 0},
            },
        },
    },
    "corridor_medium": {
        "name": "Corridor Medium Traffic",
        "description": "Balanced multi-junction corridor with varied per-junction cross-street volumes.",
        "signal_mode": "fixed",
        "preset": "normal",
        "junction_rates": {
            "INT_A": {
                "EAST": {"CAR": 20, "BIKE": 10, "BUS": 2, "TRUCK": 3, "EMERGENCY": 0},
                "WEST": {"CAR": 18, "BIKE": 9, "BUS": 2, "TRUCK": 3, "EMERGENCY": 0},
            },
            "INT_B": {
                "EAST": {"CAR": 35, "BIKE": 16, "BUS": 4, "TRUCK": 6, "EMERGENCY": 0.5},
                "WEST": {"CAR": 32, "BIKE": 15, "BUS": 4, "TRUCK": 5, "EMERGENCY": 0.5},
            },
            "INT_C": {
                "EAST": {"CAR": 24, "BIKE": 12, "BUS": 2, "TRUCK": 4, "EMERGENCY": 0},
                "WEST": {"CAR": 22, "BIKE": 11, "BUS": 2, "TRUCK": 4, "EMERGENCY": 0},
            },
            "INT_D": {
                "EAST": {"CAR": 16, "BIKE": 8, "BUS": 1, "TRUCK": 3, "EMERGENCY": 0},
                "WEST": {"CAR": 16, "BIKE": 8, "BUS": 1, "TRUCK": 3, "EMERGENCY": 0},
            },
        },
    },
    "corridor_heavy": {
        "name": "Corridor Heavy Traffic",
        "description": "Heavy multi-junction corridor demand with downstream queue buildup.",
        "signal_mode": "coordinated",
        "preset": "heavy",
        "junction_rates": {
            "INT_A": {
                "EAST": {"CAR": 30, "BIKE": 14, "BUS": 3, "TRUCK": 5, "EMERGENCY": 0.5},
                "WEST": {"CAR": 28, "BIKE": 14, "BUS": 3, "TRUCK": 5, "EMERGENCY": 0.5},
            },
            "INT_B": {
                "EAST": {"CAR": 52, "BIKE": 24, "BUS": 5, "TRUCK": 9, "EMERGENCY": 1},
                "WEST": {"CAR": 48, "BIKE": 22, "BUS": 5, "TRUCK": 8, "EMERGENCY": 1},
            },
            "INT_C": {
                "EAST": {"CAR": 42, "BIKE": 20, "BUS": 4, "TRUCK": 7, "EMERGENCY": 0.5},
                "WEST": {"CAR": 40, "BIKE": 18, "BUS": 4, "TRUCK": 7, "EMERGENCY": 0.5},
            },
            "INT_D": {
                "EAST": {"CAR": 26, "BIKE": 12, "BUS": 2, "TRUCK": 4, "EMERGENCY": 0},
                "WEST": {"CAR": 26, "BIKE": 12, "BUS": 2, "TRUCK": 4, "EMERGENCY": 0},
            },
        },
    },
    "vit_vellore_campus": {
        "name": "VIT Vellore Campus Corridor",
        "description": "4-gate campus arterial corridor (Main Gate, Gate 2/SMV, Gate 3/TT, Gate 11/SJT).",
        "signal_mode": "coordinated",
        "preset": "normal",
        "junction_rates": {
            "INT_A": {
                "EAST": {"CAR": 26, "BIKE": 22, "BUS": 4, "TRUCK": 2, "EMERGENCY": 0.5},
                "WEST": {"CAR": 24, "BIKE": 20, "BUS": 4, "TRUCK": 2, "EMERGENCY": 0},
            },
            "INT_B": {
                "EAST": {"CAR": 34, "BIKE": 28, "BUS": 5, "TRUCK": 2, "EMERGENCY": 0.5},
                "WEST": {"CAR": 30, "BIKE": 24, "BUS": 4, "TRUCK": 2, "EMERGENCY": 0},
            },
            "INT_C": {
                "EAST": {"CAR": 28, "BIKE": 24, "BUS": 4, "TRUCK": 1, "EMERGENCY": 0},
                "WEST": {"CAR": 26, "BIKE": 22, "BUS": 4, "TRUCK": 1, "EMERGENCY": 0},
            },
            "INT_D": {
                "EAST": {"CAR": 22, "BIKE": 18, "BUS": 3, "TRUCK": 1, "EMERGENCY": 0},
                "WEST": {"CAR": 20, "BIKE": 16, "BUS": 3, "TRUCK": 1, "EMERGENCY": 0},
            },
        },
    },
    "custom": {
        "name": "Custom Scenario",
        "description": "User-configured demand, signal mode, and emergency vehicles.",
        "signal_mode": "fixed",
        "preset": "normal",
    },
}


def generate_random_rates() -> Dict[str, Dict[str, float]]:
    return {
        d: {
            "CAR": random.randint(15, 75),
            "BIKE": random.randint(5, 35),
            "BUS": random.randint(1, 8),
            "TRUCK": random.randint(2, 14),
            "EMERGENCY": random.choice([0, 0.5, 1, 2]),
        }
        for d in ("NORTH", "SOUTH", "EAST", "WEST")
    }
