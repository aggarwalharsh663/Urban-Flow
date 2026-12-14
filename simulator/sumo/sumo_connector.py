# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""SUMO (Simulation of Urban MObility) connector and network/route exporter."""
from __future__ import annotations
import os
import shutil
import subprocess
from typing import Dict, List, Optional

try:
    import traci
    import sumolib
    TRACI_AVAILABLE = True
except ImportError:
    traci = None
    sumolib = None
    TRACI_AVAILABLE = False


class SumoConnector:
    """Manages SUMO binary discovery, .sumocfg generation, and TraCI lifecycle."""

    def __init__(self, work_dir: str) -> None:
        self.work_dir = work_dir
        os.makedirs(self.work_dir, exist_ok=True)
        self.sumo_bin = shutil.which("sumo") or r"C:\Program Files (x86)\SUMO\bin\sumo.exe"
        self.netconvert_bin = shutil.which("netconvert") or r"C:\Program Files (x86)\SUMO\bin\netconvert.exe"
        self.connected = False

    def is_available(self) -> bool:
        return TRACI_AVAILABLE and os.path.exists(self.sumo_bin)

    def generate_corridor_config(self) -> str:
        """Generate SUMO nodes, edges, routes, and .sumocfg for the 4-intersection corridor."""
        nod_path = os.path.join(self.work_dir, "corridor.nod.xml")
        edg_path = os.path.join(self.work_dir, "corridor.edg.xml")
        net_path = os.path.join(self.work_dir, "corridor.net.xml")
        rou_path = os.path.join(self.work_dir, "corridor.rou.xml")
        cfg_path = os.path.join(self.work_dir, "corridor.sumocfg")

        nodes_xml = """<nodes>
    <node id="N_TOP" x="0.0" y="220.0" type="priority"/>
    <node id="INT_A" x="0.0" y="120.0" type="traffic_light"/>
    <node id="INT_B" x="0.0" y="0.0" type="traffic_light"/>
    <node id="INT_C" x="0.0" y="-120.0" type="traffic_light"/>
    <node id="INT_D" x="0.0" y="-240.0" type="traffic_light"/>
    <node id="S_BOT" x="0.0" y="-340.0" type="priority"/>
    <node id="W_A" x="-135.0" y="120.0" type="priority"/>
    <node id="E_A" x="135.0" y="120.0" type="priority"/>
    <node id="W_B" x="-135.0" y="0.0" type="priority"/>
    <node id="E_B" x="135.0" y="0.0" type="priority"/>
    <node id="W_C" x="-135.0" y="-120.0" type="priority"/>
    <node id="E_C" x="135.0" y="-120.0" type="priority"/>
    <node id="W_D" x="-135.0" y="-240.0" type="priority"/>
    <node id="E_D" x="135.0" y="-240.0" type="priority"/>
</nodes>"""
        edges_xml = """<edges>
    <edge id="N_A" from="N_TOP" to="INT_A" numLanes="3" speed="15.0"/>
    <edge id="A_N" from="INT_A" to="N_TOP" numLanes="3" speed="15.0"/>
    <edge id="A_B" from="INT_A" to="INT_B" numLanes="3" speed="15.0"/>
    <edge id="B_A" from="INT_B" to="INT_A" numLanes="3" speed="15.0"/>
    <edge id="B_C" from="INT_B" to="INT_C" numLanes="3" speed="15.0"/>
    <edge id="C_B" from="INT_C" to="INT_B" numLanes="3" speed="15.0"/>
    <edge id="C_D" from="INT_C" to="INT_D" numLanes="3" speed="15.0"/>
    <edge id="D_C" from="INT_D" to="INT_C" numLanes="3" speed="15.0"/>
    <edge id="D_S" from="INT_D" to="S_BOT" numLanes="3" speed="15.0"/>
    <edge id="S_D" from="S_BOT" to="INT_D" numLanes="3" speed="15.0"/>
    <edge id="WB_IN" from="W_B" to="INT_B" numLanes="3" speed="14.0"/>
    <edge id="WB_OUT" from="INT_B" to="W_B" numLanes="3" speed="14.0"/>
    <edge id="EB_IN" from="E_B" to="INT_B" numLanes="3" speed="14.0"/>
    <edge id="EB_OUT" from="INT_B" to="E_B" numLanes="3" speed="14.0"/>
</edges>"""
        routes_xml = """<routes>
    <vType id="car" accel="2.8" decel="4.5" length="4.4" maxSpeed="15.0"/>
    <vType id="bike" accel="4.0" decel="5.5" length="2.1" maxSpeed="18.0"/>
    <vType id="bus" accel="1.5" decel="3.3" length="9.5" maxSpeed="12.0"/>
    <vType id="truck" accel="1.4" decel="3.2" length="7.6" maxSpeed="11.5"/>
    <vType id="ambulance" accel="3.8" decel="5.5" length="5.6" maxSpeed="21.0" vClass="emergency"/>
    <route id="ns_corridor" edges="N_A A_B B_C C_D D_S"/>
    <route id="sn_corridor" edges="S_D D_C C_B B_A A_N"/>
    <route id="we_b" edges="WB_IN EB_OUT"/>
    <route id="ew_b" edges="EB_IN WB_OUT"/>
    <flow id="f_ns" type="car" route="ns_corridor" begin="0" end="3600" vehsPerHour="400"/>
    <flow id="f_sn" type="car" route="sn_corridor" begin="0" end="3600" vehsPerHour="400"/>
    <flow id="f_we" type="car" route="we_b" begin="0" end="3600" vehsPerHour="300"/>
    <flow id="f_ew" type="car" route="ew_b" begin="0" end="3600" vehsPerHour="300"/>
</routes>"""

        with open(nod_path, "w", encoding="utf-8") as f:
            f.write(nodes_xml)
        with open(edg_path, "w", encoding="utf-8") as f:
            f.write(edges_xml)
        with open(rou_path, "w", encoding="utf-8") as f:
            f.write(routes_xml)

        if os.path.exists(self.netconvert_bin):
            subprocess.run(
                [self.netconvert_bin, "--node-files", nod_path, "--edge-files", edg_path, "--output-file", net_path],
                check=False,
                capture_output=True,
            )

        cfg_xml = f"""<configuration>
    <input>
        <net-file value="corridor.net.xml"/>
        <route-files value="corridor.rou.xml"/>
    </input>
    <time>
        <begin value="0"/>
        <step-length value="0.2"/>
    </time>
</configuration>"""
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write(cfg_xml)
        return cfg_path

    def start(self) -> bool:
        if not self.is_available():
            return False
        cfg_path = self.generate_corridor_config()
        traci.start([self.sumo_bin, "-c", cfg_path, "--no-warnings", "true"])
        self.connected = True
        return True

    def stop(self) -> None:
        if self.connected and traci is not None:
            try:
                traci.close()
            except Exception:
                pass
        self.connected = False
