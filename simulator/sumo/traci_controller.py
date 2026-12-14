# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""TraCI telemetry bridge for exchanging vehicle, signal, queue, and emergency data with SUMO."""
from __future__ import annotations
from typing import Dict, List
from sumo.sumo_connector import SumoConnector, traci


class TraCIController:
    def __init__(self, connector: SumoConnector) -> None:
        self.connector = connector

    def step_and_collect(self) -> dict:
        """Advance SUMO one step and return standardized telemetry dictionary."""
        if not self.connector.connected or traci is None:
            return {"connected": False, "vehicles": [], "signals": {}}

        traci.simulationStep()
        vehicles: List[dict] = []
        for vid in traci.vehicle.getIDList():
            x, y = traci.vehicle.getPosition(vid)
            vehicles.append({
                "id": vid,
                "x": round(x, 2),
                "z": round(-y, 2),
                "speed": round(traci.vehicle.getSpeed(vid) * 3.6, 1),
                "wait_time": round(traci.vehicle.getWaitingTime(vid), 1),
                "route": traci.vehicle.getRouteID(vid),
            })

        signals: Dict[str, dict] = {}
        for tls_id in traci.trafficlight.getIDList():
            signals[tls_id] = {
                "state": traci.trafficlight.getRedYellowGreenState(tls_id),
                "phase": traci.trafficlight.getPhase(tls_id),
            }

        return {
            "connected": True,
            "sim_time": traci.simulation.getTime(),
            "vehicles": vehicles,
            "signals": signals,
        }

    def set_signal_state(self, tls_id: str, ryg_state: str) -> bool:
        if not self.connector.connected or traci is None:
            return False
        traci.trafficlight.setRedYellowGreenState(tls_id, ryg_state)
        return True
