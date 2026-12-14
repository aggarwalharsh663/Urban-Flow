"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Automated tests for Indian AmbulanceDetector & EmergencyCorridorCoordinator.
"""
from __future__ import annotations

import os
import sys
import time
import unittest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.ambulance_detector import AmbulanceDetector, AmbulanceDetectorConfig
from services.emergency_corridor import EmergencyCorridorConfig, EmergencyCorridorCoordinator


def _jstates(active_app: str = "EAST", active_color: str = "GREEN") -> dict:
    return {
        jid: {
            "active_approach": active_app,
            "active_color": active_color,
            "queue_lengths_by_approach": {"NORTH": 4, "SOUTH": 2, "EAST": 3, "WEST": 1},
        }
        for jid in ("INT_A", "INT_B", "INT_C", "INT_D")
    }


class TestEmergencyCorridorPriority(unittest.TestCase):
    def test_model_not_claimed_trained_without_weights(self):
        det = AmbulanceDetector()
        status = det.get_model_status()
        self.assertFalse(status["model_trained"])
        self.assertEqual(status["class_name"], "ambulance")

    def test_false_detection_and_lost_detection_in_camera_detector(self):
        now = time.time()
        det = AmbulanceDetector(
            AmbulanceDetectorConfig(confidence_threshold=0.70, required_consecutive_frames=3, max_missed_frames=1)
        )

        # False / low-confidence single-frame detection -> REJECTED, not confirmed
        ev1 = det.process_frame_detection(
            junction_id="INT_A",
            approach="NORTH",
            destination_route=["INT_A", "INT_B", "INT_C"],
            detected=True,
            confidence=0.45,
            source="camera",
            now_epoch=now,
        )
        self.assertEqual(ev1["confirmation_status"], "REJECTED")

        # 2 hits then lost before 3rd consecutive frame -> LOST
        h1 = det.process_frame_detection(
            junction_id="INT_A", approach="NORTH", destination_route=["INT_A", "INT_B"],
            detected=True, confidence=0.88, source="camera", now_epoch=now + 0.5,
        )
        h2 = det.process_frame_detection(
            junction_id="INT_A", approach="NORTH", destination_route=["INT_A", "INT_B"],
            detected=True, confidence=0.90, source="camera", now_epoch=now + 1.0,
        )
        self.assertEqual(h1["confirmation_status"], "PENDING")
        self.assertEqual(h2["confirmation_status"], "PENDING")

        lost = det.process_frame_detection(
            junction_id="INT_A", approach="NORTH", destination_route=["INT_A", "INT_B"],
            detected=False, confidence=0.0, source="camera", now_epoch=now + 1.5,
        )
        self.assertEqual(lost["confirmation_status"], "LOST")

    def test_one_ambulance_end_to_end_and_normal_restoration(self):
        now = time.time()
        det = AmbulanceDetector(AmbulanceDetectorConfig(confidence_threshold=0.65, required_consecutive_frames=3))
        coord = EmergencyCorridorCoordinator(EmergencyCorridorConfig(corridor_order=["INT_A", "INT_B", "INT_C"]))

        # 3 consecutive camera frames confirm ambulance
        ev = None
        for i in range(3):
            ev = det.process_frame_detection(
                junction_id="INT_A",
                approach="NORTH",
                destination_route=["INT_A", "INT_B", "INT_C"],
                detected=True,
                confidence=0.91,
                source="camera",
                eta_seconds=4.0,
                now_epoch=now + i * 0.5,
            )
        self.assertEqual(ev["confirmation_status"], "CONFIRMED")
        self.assertEqual(ev["source"], "camera")

        coord.receive_emergency_event(ev, now_epoch=now + 1.0)
        dec = coord.evaluate_priority(_jstates(active_app="EAST", active_color="GREEN"), now_epoch=now + 1.0)

        # INT_A and INT_B are within prep_lead_time_s and require clearance before green
        self.assertTrue(dec["INT_A"]["emergency_active"])
        self.assertEqual(dec["INT_A"]["priority_approach"], "NORTH")
        self.assertTrue(dec["INT_A"]["requires_clearance_before_green"])
        self.assertGreaterEqual(dec["INT_A"]["clearance"]["yellow_s"], 3.0)
        self.assertGreaterEqual(dec["INT_A"]["clearance"]["all_red_s"], 1.0)
        self.assertGreaterEqual(dec["INT_A"]["clearance"]["pedestrian_clearance_s"], 4.0)

        # Pass INT_A, INT_B, INT_C -> normal adaptive restored
        coord.update_ambulance_progress(ev["emergency_id"], passed_junction="INT_A", now_epoch=now + 5.0)
        coord.update_ambulance_progress(ev["emergency_id"], passed_junction="INT_B", now_epoch=now + 12.0)
        coord.update_ambulance_progress(ev["emergency_id"], passed_junction="INT_C", now_epoch=now + 19.0)

        dec_after = coord.evaluate_priority(_jstates(), now_epoch=now + 20.0)
        for jid in ("INT_A", "INT_B", "INT_C"):
            self.assertEqual(dec_after[jid]["mode"], "NORMAL_ADAPTIVE")
            self.assertFalse(dec_after[jid]["emergency_active"])

    def test_two_ambulances_same_route_and_conflicting_routes(self):
        now = time.time()
        det = AmbulanceDetector()
        coord = EmergencyCorridorCoordinator(EmergencyCorridorConfig(corridor_order=["INT_A", "INT_B", "INT_C"]))

        # Two ambulances on same NORTH route (simulated events independent of vision model)
        amb1 = det.create_simulated_emergency_event(
            emergency_id="AMB_1", source_junction="INT_A", destination_route=["INT_A", "INT_B", "INT_C"],
            approach="NORTH", eta_seconds=3.0, now_epoch=now,
        )
        amb2 = det.create_simulated_emergency_event(
            emergency_id="AMB_2", source_junction="INT_A", destination_route=["INT_A", "INT_B", "INT_C"],
            approach="NORTH", eta_seconds=6.0, now_epoch=now,
        )
        coord.receive_emergency_event(amb1, now_epoch=now)
        coord.receive_emergency_event(amb2, now_epoch=now)

        dec_same = coord.evaluate_priority(_jstates(), now_epoch=now)
        self.assertEqual(dec_same["INT_B"]["compatible_emergencies"], ["AMB_1", "AMB_2"])
        self.assertEqual(dec_same["INT_B"]["deferred_emergencies"], [])

        # Add conflicting ambulance on EAST at INT_B with earlier ETA -> recalculates priority dynamically
        amb_east = det.create_simulated_emergency_event(
            emergency_id="AMB_EAST", source_junction="INT_B", destination_route=["INT_B"],
            approach="EAST", eta_seconds=1.5, now_epoch=now,
        )
        coord.receive_emergency_event(amb_east, now_epoch=now)
        dec_conf = coord.evaluate_priority(_jstates(), now_epoch=now)
        self.assertEqual(dec_conf["INT_B"]["winning_emergency_id"], "AMB_EAST")
        self.assertEqual(dec_conf["INT_B"]["priority_approach"], "EAST")
        self.assertEqual(len(dec_conf["INT_B"]["deferred_emergencies"]), 2)

        # Recalculate priority when AMB_EAST ETA is delayed past AMB_1
        coord.update_ambulance_progress("AMB_EAST", new_eta_epoch=now + 12.0, now_epoch=now + 0.5)
        dec_recalc = coord.evaluate_priority(_jstates(), now_epoch=now + 0.5)
        self.assertEqual(dec_recalc["INT_B"]["winning_emergency_id"], "AMB_1")
        self.assertEqual(dec_recalc["INT_B"]["priority_approach"], "NORTH")

    def test_ambulance_stops_or_changes_route(self):
        now = time.time()
        det = AmbulanceDetector()
        coord = EmergencyCorridorCoordinator(EmergencyCorridorConfig(corridor_order=["INT_A", "INT_B", "INT_C", "INT_D"]))

        amb = det.create_simulated_emergency_event(
            emergency_id="AMB_ROUTE", source_junction="INT_A", destination_route=["INT_A", "INT_B", "INT_C", "INT_D"],
            approach="NORTH", eta_seconds=2.0, now_epoch=now,
        )
        coord.receive_emergency_event(amb, now_epoch=now)

        # Ambulance stops -> releases downstream preemption
        coord.update_ambulance_progress("AMB_ROUTE", stopped=True, now_epoch=now + 1.0)
        dec_stopped = coord.evaluate_priority(_jstates(), now_epoch=now + 1.0)
        self.assertEqual(dec_stopped["INT_B"]["mode"], "NORMAL_ADAPTIVE")

        # Ambulance resumes and changes route to only INT_B (skips INT_C, INT_D)
        coord.update_ambulance_progress(
            "AMB_ROUTE", stopped=False, new_route=["INT_B"], new_eta_epoch=now + 3.0, now_epoch=now + 2.0
        )
        dec_changed = coord.evaluate_priority(_jstates(), now_epoch=now + 2.0)
        self.assertTrue(dec_changed["INT_B"]["emergency_active"])
        self.assertFalse(dec_changed["INT_C"]["emergency_active"])
        self.assertFalse(dec_changed["INT_D"]["emergency_active"])

    def test_emergency_timeout_restores_normal_operation(self):
        now = time.time()
        det = AmbulanceDetector()
        coord = EmergencyCorridorCoordinator(
            EmergencyCorridorConfig(corridor_order=["INT_A", "INT_B", "INT_C"], emergency_timeout_s=10.0, max_preemption_s=8.0)
        )
        amb = det.create_simulated_emergency_event(
            emergency_id="AMB_TMO", source_junction="INT_A", destination_route=["INT_A", "INT_B", "INT_C"],
            approach="NORTH", eta_seconds=2.0, now_epoch=now,
        )
        coord.receive_emergency_event(amb, now_epoch=now)
        dec1 = coord.evaluate_priority(_jstates(), now_epoch=now)
        self.assertTrue(dec1["INT_A"]["emergency_active"])

        # After timeout expires, emergency is released and normal adaptive resumes
        dec2 = coord.evaluate_priority(_jstates(), now_epoch=now + 12.0)
        self.assertEqual(dec2["INT_A"]["mode"], "NORMAL_ADAPTIVE")
        self.assertFalse(dec2["INT_A"]["emergency_active"])
        self.assertTrue(any(e["action"] == "EMERGENCY_TIMEOUT_RELEASED" for e in coord.decision_log))


if __name__ == "__main__":
    unittest.main()
