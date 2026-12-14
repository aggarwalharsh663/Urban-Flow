"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

End-to-End Synchronized Map & 3D Simulation Demonstration Test:
Connects Urban Flow's SimBridgeClient, TrafficInputManager, and CorridorRuntime
to a live local TrafficSimulation instance over localhost HTTP.
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

UF_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM_DIR = r"C:\Users\HARSH AGGARWAL\OneDrive\Desktop\TrafficSimulation\TrafficSimulation"

if UF_BACKEND_DIR not in sys.path:
    sys.path.insert(0, UF_BACKEND_DIR)

from services.corridor_runtime import CorridorRuntime
from services.traffic_input import TrafficInputManager
from sim_bridge_client import SimBridgeClient

# Put SIM_DIR first so `main.game` and `simulation.*` resolve to TrafficSimulation
sys.path.insert(0, SIM_DIR)


class TestEndToEndSynchronizedDemo(unittest.TestCase):
    def test_live_synchronized_corridor_and_3d_simulation(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("sim_game", os.path.join(SIM_DIR, "main", "game.py"))
        sim_game = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sim_game)
        from simulation.simulator import TrafficSimulator

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Boot real TrafficSimulator + GameHandler on ephemeral localhost port
            sim_game.SIM = TrafficSimulator(tmp)
            sim_game.SIM.configure_corridor(num_junctions=3, spacing=120.0)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), sim_game.GameHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()

            try:
                client = SimBridgeClient(base_url=f"http://127.0.0.1:{port}", timeout=2.0)
                input_mgr = TrafficInputManager(valid_junctions=("INT_A", "INT_B", "INT_C"))
                runtime = CorridorRuntime()
                runtime.set_control_mode("coordinated_emergency")

                # 2. Verify health & read-only initial state
                c_h, b_h = client.check_health()
                self.assertEqual(c_h, 200)
                self.assertTrue(b_h["bridge_health"]["connected"])
                self.assertEqual(b_h["num_junctions"], 3)

                # 3. Step simulation and verify time + vehicle movement + signal sync
                for _ in range(30):
                    sim_game.SIM.step(1.0 / 30.0)

                c_st1, st1 = client.get_state()
                self.assertEqual(c_st1, 200)
                t1 = st1["sim_time"]
                self.assertGreater(t1, 0.5)
                self.assertEqual(set(st1["signals"].keys()), {"INT_A", "INT_B", "INT_C"})
                self.assertGreater(len(st1["vehicles"]), 0)

                # 4. Ingest live Mode B simulation states into Urban Flow without altering controller
                c_j, b_j = client.get_junction_states(("INT_A", "INT_B", "INT_C"))
                self.assertEqual(c_j, 200)
                ingested = input_mgr.ingest_simulation_states(b_j["junctions"])
                self.assertEqual(len(ingested), 3)
                obs = input_mgr.get_all_observations(source="simulation")["junctions"]
                eval_res = runtime.evaluate(obs, sim_signals=st1["signals"])
                self.assertTrue(eval_res["has_live_observations"])

                # 5. Dispatch emergency event and verify both Urban Flow & Simulator track it
                emg_res = runtime.trigger_simulated_emergency(
                    source_junction="INT_A",
                    destination_route=["INT_A", "INT_B", "INT_C"],
                    approach="NORTH",
                    eta_seconds=4.0,
                )
                ev = dict(emg_res["event"])
                ev["schema_version"] = "1.0.0"
                ev["message_id"] = f"e2e_{ev['emergency_id']}"
                c_e, b_e = client.send_emergency_event(ev, ("INT_A", "INT_B", "INT_C"))
                self.assertEqual(c_e, 200)
                self.assertIsNotNone(b_e["spawned_vehicle_id"])

                # 6. Pause and Resume over bridge
                c_p, b_p = client.control_simulation("pause")
                self.assertEqual(c_p, 200)
                self.assertTrue(b_p["paused"])

                sim_game.SIM.step(1.0 / 30.0)  # Should not advance while paused
                _, st_paused = client.get_state()
                self.assertEqual(st_paused["sim_time"], b_p["sim_time"])

                c_r, b_r = client.control_simulation("resume")
                self.assertEqual(c_r, 200)
                self.assertFalse(b_r["paused"])
            finally:
                srv.shutdown()
                srv.server_close()

            # 7. Connection interruption detected cleanly after server stops
            c_down, _ = client.check_health()
            self.assertEqual(c_down, 503)
            self.assertEqual(client.get_health_status()["status"], "DISCONNECTED")


if __name__ == "__main__":
    unittest.main()
