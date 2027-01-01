# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Model registry & class-schema abstraction for backward-compatible multi-model support:
# - Legacy COCO models (yolov8n/s/m.pt)
# - Custom 6-class Indian traffic models (Experiment E candidate, Experiment D rollback)

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODELS_DIR = BACKEND_DIR / "models"

EXPERIMENT_E_FILENAME = "urbanflow_yolov8s_E_best.pt"
EXPERIMENT_E_SHA256 = "f18e0ef89fe4a6d8d12caba2ce23fb6d0dcf2a9c541b13abce4d0d0093b3a2ee"

EXPERIMENT_D_FILENAME = "urbanflow_yolov8s_D_best.pt"
EXPERIMENT_D_SHA256 = "765874aa736b55b2d3587e99be53acaeab22883e1355bf97ea3985d812a7c128"

INDIAN_6CLASS_NAMES: dict[int, str] = {
    0: "two_wheeler",
    1: "car",
    2: "auto_rickshaw",
    3: "bus",
    4: "truck",
    5: "cycle",
}

COCO_NAMES_SUBSET: dict[int, str] = {
    0: "person",
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
    67: "cell phone",
}


@dataclass(frozen=True)
class ModelClassProfile:
    """Class mapping, filtering rules, PCU weights, and default inference parameters."""

    schema_name: str
    class_map: dict[int, str]
    detection_class_ids: list[int]
    vehicle_classes: frozenset[str]
    pedestrian_class_id: int | None
    overhead_car_alias_id: int | None
    two_wheeler_names: frozenset[str]
    pcu_weights: dict[str, float]
    default_imgsz: int
    default_conf: float
    default_iou: float
    default_max_det: int


COCO_PROFILE = ModelClassProfile(
    schema_name="coco",
    class_map=COCO_NAMES_SUBSET,
    detection_class_ids=[0, 2, 3, 5, 7, 67],
    vehicle_classes=frozenset({"car", "motorcycle", "bus", "truck"}),
    pedestrian_class_id=0,
    overhead_car_alias_id=67,
    two_wheeler_names=frozenset({"motorcycle", "bicycle", "motorbike", "scooter", "bike"}),
    pcu_weights={"car": 1.0, "motorcycle": 0.5, "bus": 3.0, "truck": 3.0},
    default_imgsz=640,
    default_conf=0.25,
    default_iou=0.70,
    default_max_det=300,
)

INDIAN_6CLASS_PROFILE = ModelClassProfile(
    schema_name="indian_6class",
    class_map=INDIAN_6CLASS_NAMES,
    detection_class_ids=[0, 1, 2, 3, 4, 5],
    vehicle_classes=frozenset(INDIAN_6CLASS_NAMES.values()),
    pedestrian_class_id=None,
    overhead_car_alias_id=None,
    two_wheeler_names=frozenset(
        {"two_wheeler", "cycle", "motorcycle", "bicycle", "motorbike", "scooter", "bike"}
    ),
    pcu_weights={
        "two_wheeler": 0.5,
        "car": 1.0,
        "auto_rickshaw": 1.0,
        "bus": 3.0,
        "truck": 3.0,
        "cycle": 0.25,
    },
    default_imgsz=832,
    default_conf=0.325,
    default_iou=0.70,
    default_max_det=300,
)


@dataclass(frozen=True)
class RegisteredModel:
    model_id: str
    display_name: str
    filename: str
    path: Path
    expected_sha256: str | None
    profile: ModelClassProfile
    role: str


REGISTERED_MODELS: dict[str, RegisteredModel] = {
    "experiment_e": RegisteredModel(
        model_id="experiment_e",
        display_name="UrbanFlow YOLOv8s Experiment E (6-class Indian traffic)",
        filename=EXPERIMENT_E_FILENAME,
        path=MODELS_DIR / EXPERIMENT_E_FILENAME,
        expected_sha256=EXPERIMENT_E_SHA256,
        profile=INDIAN_6CLASS_PROFILE,
        role="candidate",
    ),
    "experiment_d": RegisteredModel(
        model_id="experiment_d",
        display_name="UrbanFlow YOLOv8s Experiment D (6-class Indian traffic, rollback)",
        filename=EXPERIMENT_D_FILENAME,
        path=MODELS_DIR / EXPERIMENT_D_FILENAME,
        expected_sha256=EXPERIMENT_D_SHA256,
        profile=INDIAN_6CLASS_PROFILE,
        role="rollback",
    ),
}


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_registered_model(entry: RegisteredModel) -> bool:
    if not entry.path.is_file():
        return False
    if not entry.expected_sha256:
        return True
    return compute_sha256(entry.path) == entry.expected_sha256.lower()


def is_indian_6class_names(names: Any) -> bool:
    if not isinstance(names, dict) or len(names) != 6:
        return False
    normalized = {int(k): str(v).strip().lower() for k, v in names.items() if str(k).isdigit()}
    return normalized == INDIAN_6CLASS_NAMES


def resolve_selected_model_id() -> str | None:
    raw = os.getenv("URBANFLOW_MODEL_ID", "").strip().lower()
    return raw or None


def resolve_model_entry(model_path: Path | None = None, model_names: Any = None) -> RegisteredModel | None:
    selected_id = resolve_selected_model_id()
    if selected_id in REGISTERED_MODELS:
        entry = REGISTERED_MODELS[selected_id]
        if model_path is None or Path(model_path).resolve() == entry.path.resolve():
            return entry
    if model_path is not None:
        resolved = Path(model_path).resolve()
        for entry in REGISTERED_MODELS.values():
            if entry.path.is_file() and resolved == entry.path.resolve():
                return entry
        low = resolved.name.lower()
        if "yolov8s_e" in low or "_e_best" in low:
            return REGISTERED_MODELS["experiment_e"]
        if "yolov8s_d" in low or "_d_best" in low or "d_low_lr" in low:
            return REGISTERED_MODELS["experiment_d"]
    if is_indian_6class_names(model_names):
        return REGISTERED_MODELS["experiment_e"]
    return None


def get_profile_for_model(model_path: Path | None = None, model_names: Any = None) -> ModelClassProfile:
    if is_indian_6class_names(model_names):
        return INDIAN_6CLASS_PROFILE
    entry = resolve_model_entry(model_path=model_path, model_names=model_names)
    if entry is not None:
        return entry.profile
    if model_path is not None:
        low = Path(model_path).name.lower()
        if any(tok in low for tok in ("yolov8s_e", "yolov8s_d", "urbanflow_s1_6class", "6class")):
            return INDIAN_6CLASS_PROFILE
    return COCO_PROFILE


def get_inference_params(profile: ModelClassProfile) -> dict[str, Any]:
    def _env_int(name: str, default: int, lo: int, hi: int) -> int:
        try:
            raw = os.getenv(name, "").strip()
            return max(lo, min(hi, int(raw))) if raw else default
        except ValueError:
            return default

    def _env_float(name: str, default: float, lo: float, hi: float) -> float:
        try:
            raw = os.getenv(name, "").strip()
            return max(lo, min(hi, float(raw))) if raw else default
        except ValueError:
            return default

    return {
        "imgsz": (_env_int("URBANFLOW_IMGSZ", profile.default_imgsz, 320, 1280) // 32) * 32,
        "conf": _env_float("URBANFLOW_CONF", profile.default_conf, 0.01, 0.99),
        "iou": _env_float("URBANFLOW_IOU", profile.default_iou, 0.05, 0.99),
        "max_det": _env_int("URBANFLOW_MAX_DET", profile.default_max_det, 10, 1000),
    }


def list_available_models() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for entry in REGISTERED_MODELS.values():
        present = entry.path.is_file()
        items.append(
            {
                "model_id": entry.model_id,
                "display_name": entry.display_name,
                "filename": entry.filename,
                "role": entry.role,
                "class_schema": entry.profile.schema_name,
                "classes": dict(entry.profile.class_map),
                "available": present,
                "default_imgsz": entry.profile.default_imgsz,
                "default_conf": entry.profile.default_conf,
                "default_iou": entry.profile.default_iou,
                "default_max_det": entry.profile.default_max_det,
            }
        )
    for legacy in ("yolov8s.pt", "yolov8n.pt", "yolov8m.pt"):
        p = BACKEND_DIR / legacy
        if p.is_file():
            items.append(
                {
                    "model_id": f"coco_{p.stem}",
                    "display_name": f"Legacy COCO {p.name}",
                    "filename": p.name,
                    "role": "legacy",
                    "class_schema": "coco",
                    "classes": dict(COCO_NAMES_SUBSET),
                    "available": True,
                    "default_imgsz": 640,
                    "default_conf": 0.25,
                    "default_iou": 0.70,
                    "default_max_det": 300,
                }
            )
    return items
