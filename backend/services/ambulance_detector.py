"""
Urban Flow - Adaptive Traffic Signal System
Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

Original Author & Sole Intellectual Property Owner: Urban Flow
Any additions, modifications, or contributed files to this project automatically
and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

Dedicated Indian Ambulance Detection & Consecutive-Frame Confirmation Module.
Kept separate from the general YOLOv8 vehicle detector (services/detection.py).
NOTE: `model_trained` remains False until an Indian ambulance dataset is trained and validated.
"""
from __future__ import annotations

import logging
import math
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger("urban_flow.ambulance_detector")

AMBULANCE_CLASS_NAME = "ambulance"
VALID_DETECTION_SOURCES = ("camera", "simulation")


@dataclass
class AmbulanceTrainingConfig:
    """Configuration for training a dedicated Indian ambulance YOLOv8 model."""

    class_name: str = AMBULANCE_CLASS_NAME
    base_model: str = "yolov8n.pt"
    weights_path: str = "models/indian_ambulance_yolov8n.pt"
    dataset_yaml_path: str = "datasets/indian_ambulance/data.yaml"
    dataset_license: str = "CC-BY-4.0 / Open-Source Indian Emergency Vehicle Dataset"
    epochs: int = 50
    imgsz: int = 640
    min_validation_map50: float = 0.75
    model_trained: bool = False
    validation_map50: Optional[float] = None


@dataclass
class AmbulanceDetectorConfig:
    confidence_threshold: float = 0.65
    required_consecutive_frames: int = 3
    max_missed_frames: int = 2
    default_speed_mps: float = 18.0


class AmbulanceDetector:
    """
    Dedicated Indian ambulance detector with consecutive-frame confirmation
    and strict separation between real camera detections and simulation events.
    """

    def __init__(
        self,
        config: Optional[AmbulanceDetectorConfig] = None,
        training_config: Optional[AmbulanceTrainingConfig] = None,
    ) -> None:
        self.config = config or AmbulanceDetectorConfig()
        self.training_config = training_config or AmbulanceTrainingConfig()
        # Keyed by (source, junction_id, approach) so camera and simulation never mix
        self._frame_streaks: Dict[tuple[str, str, str], dict] = {}

    def get_model_status(self) -> dict:
        weights_exists = Path(self.training_config.weights_path).is_file()
        is_ready = bool(self.training_config.model_trained and weights_exists)
        return {
            "class_name": self.training_config.class_name,
            "weights_path": self.training_config.weights_path,
            "weights_present": weights_exists,
            "model_trained": is_ready,
            "validation_map50": self.training_config.validation_map50,
            "dataset_license": self.training_config.dataset_license,
        }

    def record_training_validation(self, weights_path: str, map50: float) -> bool:
        """Mark model as trained ONLY if weights file exists on disk and mAP50 meets threshold."""
        if not Path(weights_path).is_file():
            self.training_config.model_trained = False
            raise FileNotFoundError(f"Trained ambulance weights not found at {weights_path}")
        if not math.isfinite(map50) or map50 < self.training_config.min_validation_map50:
            self.training_config.model_trained = False
            self.training_config.validation_map50 = map50
            return False
        self.training_config.weights_path = weights_path
        self.training_config.validation_map50 = round(float(map50), 4)
        self.training_config.model_trained = True
        return True

    def process_frame_detection(
        self,
        *,
        junction_id: str,
        approach: str,
        destination_route: List[str],
        detected: bool,
        confidence: float = 0.0,
        source: str = "camera",
        emergency_id: Optional[str] = None,
        eta_seconds: float = 10.0,
        now_epoch: Optional[float] = None,
    ) -> dict:
        """
        Process a single frame observation for an ambulance on (source, junction_id, approach).
        Requires `required_consecutive_frames` detections >= `confidence_threshold` to confirm.
        """
        src = str(source or "").strip().lower()
        if src not in VALID_DETECTION_SOURCES:
            raise ValueError(f"Invalid source: {source!r}")
        app = str(approach or "").strip().upper()
        now = time.time() if now_epoch is None else float(now_epoch)

        conf = float(confidence)
        if not math.isfinite(conf) or conf < 0.0 or conf > 1.0:
            raise ValueError(f"Invalid confidence: {confidence!r} (must be in [0, 1])")

        key = (src, junction_id, app)
        state = self._frame_streaks.get(key)
        if state is None:
            state = {
                "emergency_id": emergency_id or f"EMG_{src.upper()}_{junction_id}_{app}_{uuid.uuid4().hex[:6]}",
                "consecutive_hits": 0,
                "missed_frames": 0,
                "status": "PENDING",
                "last_confidence": 0.0,
            }
            self._frame_streaks[key] = state

        if detected and conf >= self.config.confidence_threshold:
            state["consecutive_hits"] += 1
            state["missed_frames"] = 0
            state["last_confidence"] = round(conf, 4)
            if state["consecutive_hits"] >= self.config.required_consecutive_frames:
                state["status"] = "CONFIRMED"
            else:
                state["status"] = "PENDING"
        else:
            state["missed_frames"] += 1
            if not detected or conf < self.config.confidence_threshold:
                if state["status"] != "CONFIRMED":
                    # Reset streak on false/weak detection before confirmation
                    state["consecutive_hits"] = 0
                    state["status"] = "REJECTED" if detected else "LOST"
                elif state["missed_frames"] > self.config.max_missed_frames:
                    state["consecutive_hits"] = 0
                    state["status"] = "LOST"

        event = {
            "emergency_id": state["emergency_id"],
            "vehicle_type": "Ambulance",
            "source": src,
            "source_junction": junction_id,
            "destination_route": list(destination_route),
            "approach": app,
            "estimated_arrival_time": round(now + max(0.0, float(eta_seconds)), 3),
            "confidence": round(conf, 4),
            "confirmation_status": state["status"],
            "consecutive_hits": state["consecutive_hits"],
            "required_consecutive_frames": self.config.required_consecutive_frames,
            "timestamp": round(now, 3),
        }

        # Reset entry after LOST/REJECTED so a future real ambulance gets a clean ID
        if state["status"] in ("LOST", "REJECTED"):
            del self._frame_streaks[key]
        return event

    def create_simulated_emergency_event(
        self,
        *,
        source_junction: str,
        destination_route: List[str],
        approach: str,
        eta_seconds: float = 8.0,
        confidence: float = 1.0,
        confirmation_status: str = "CONFIRMED",
        emergency_id: Optional[str] = None,
        now_epoch: Optional[float] = None,
    ) -> dict:
        """
        Create a simulation-generated emergency event to test corridor coordination
        independently of the vision model (explicitly tagged source='simulation').
        """
        now = time.time() if now_epoch is None else float(now_epoch)
        return {
            "emergency_id": emergency_id or f"EMG_SIM_{uuid.uuid4().hex[:8]}",
            "vehicle_type": "Ambulance",
            "source": "simulation",
            "source_junction": source_junction,
            "destination_route": list(destination_route),
            "approach": str(approach).upper(),
            "estimated_arrival_time": round(now + max(0.0, float(eta_seconds)), 3),
            "confidence": round(float(confidence), 4),
            "confirmation_status": confirmation_status,
            "timestamp": round(now, 3),
        }
