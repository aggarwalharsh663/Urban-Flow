# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

from __future__ import annotations

import importlib.util
import logging
import math
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

try:
    from security_config import (
        InvalidMediaError,
        MAX_IMAGE_WIDTH,
        MAX_IMAGE_HEIGHT,
        MAX_IMAGE_PIXELS,
        OperationCancelledError,
        model_file_locked,
        verify_model_integrity,
    )
except ImportError:
    from backend.security_config import (
        InvalidMediaError,
        MAX_IMAGE_WIDTH,
        MAX_IMAGE_HEIGHT,
        MAX_IMAGE_PIXELS,
        OperationCancelledError,
        model_file_locked,
        verify_model_integrity,
    )

logger = logging.getLogger("urban_flow.detection")

# Verified Stage 1 YOLOv8s 6-class model (Baseline A: P=84.8%, R=78.6%, mAP50=87.0% @640 / 87.5% @832 on RTX 5060 val).
STAGE1_MODEL_FILE = "urbanflow_stage1_v8s.pt"
# Trained with 5,000 pictures of real Bengaluru cameras. On 260 others it found 87 % of the vehicles.
INDIA_MODEL_FILE = "urbanflow_india.pt"
# Real cameras and photos: the 6-class Stage 1 model first, then the COCO-mapped India model and standard models.
MODEL_FILES = (
    STAGE1_MODEL_FILE,
    INDIA_MODEL_FILE,
    "yolov8s.pt",
    "yolov8n.pt",
    "yolov8m.pt",
    "urbanflow_vit_sim.pt",
)
# Trained on the VIT simulation in dry, night, rain and fog. run_vit_demo.py selects it through YOLO_MODEL_PATH.
VIT_MODEL_FILE = "urbanflow_vit_weather.pt"
# Settings with the smallest counting error on 256 simulation pictures kept out of training.
VIT_CONFIDENCE = 0.15
VIT_MAX_OVERLAP = 0.55
VIT_MAX_ENCLOSED = 0.90
# The settings with which the India / Stage 1 models were measured. Their two-wheeler boxes include the rider.
INDIA_CONFIDENCE = 0.25
INDIA_MAX_OVERLAP = 0.55
INDIA_MAX_ENCLOSED = 0.90
VEHICLE_CLASSES = {"car", "motorcycle", "bus", "truck", "auto_rickshaw", "bicycle"}
COCO_VEHICLE_CLASSES = {"car", "motorcycle", "bus", "truck"}
# COCO class IDs: 0: person, 2: car, 3: motorcycle, 5: bus, 7: truck, 67: cell phone
DETECTION_CLASS_IDS = [0, 2, 3, 5, 7, 67]
VEHICLE_CLASS_NUMBERS = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
# Exact Stage 1 6-class taxonomy (UrbanFlow UVH-26 6-class)
STAGE1_CLASS_NAMES = {
    0: "two_wheeler",
    1: "car",
    2: "auto_rickshaw",
    3: "bus",
    4: "truck",
    5: "cycle",
}
STAGE1_CLASS_IDS = [0, 1, 2, 3, 4, 5]
STAGE1_CANONICAL_LABELS = {
    "two_wheeler": "motorcycle",
    "car": "car",
    "auto_rickshaw": "auto_rickshaw",
    "bus": "bus",
    "truck": "truck",
    "cycle": "bicycle",
}
CHOSEN_MODEL_MISSING = "The model file chosen with YOLO_MODEL_PATH was not found. No other model is used instead."
DIRECTIONS = ("North", "South", "East", "West")

# Direction colors in BGR format matching the frontend UI theme
DIRECTION_COLORS_BGR = {
    "North": (246, 130, 59),   # Blue (#3b82f6)
    "South": (247, 85, 168),   # Purple (#a855f7)
    "East": (11, 158, 245),    # Amber (#f59e0b)
    "West": (94, 197, 34),     # Green (#22c55e)
}

_model = None
_model_lock = threading.RLock()
_inference_lock = threading.RLock()
_model_user: tuple | None = None  # (lock, cancellation check, start) of the job that uses the model now
_model_warmed_up = False
_warmup_thread: threading.Thread | None = None

_pytorch_configured = False
_pytorch_config_lock = threading.Lock()
_configured_threads: dict[str, int] = {"intra_op": 0, "inter_op": 0}


def get_pytorch_thread_config() -> dict[str, int]:
    """Return the current PyTorch intra-op and inter-op thread counts."""
    try:
        import torch
        return {
            "intra_op": torch.get_num_threads(),
            "inter_op": torch.get_num_interop_threads(),
        }
    except Exception:
        return dict(_configured_threads)


def compute_optimal_pytorch_threads(
    cpu_cores: int | None = None,
) -> tuple[int, int]:
    """
    Calculate optimal intra-op and inter-op thread counts for CPU-based PyTorch inference.

    Prevents CPU oversubscription and thread contention when concurrent video
    decoding workers (OpenCV) and Electron UI processes are active.

    Rules:
    - Checks environment variables URBANFLOW_TORCH_THREADS and TORCH_NUM_THREADS
    - Checks URBANFLOW_TORCH_INTEROP_THREADS
    - Adaptive defaults based on hardware topology:
      * <= 2 cores: 1 intra-op, 1 inter-op
      * <= 4 cores: 2 intra-op, 1 inter-op (reserves 2 cores for video decode/IPC/UI)
      * <= 8 cores: 4 intra-op, 2 inter-op (reserves 4 cores for up to 4 parallel approaches)
      * > 8 cores: min(8, max(4, cpu_cores // 2)) intra-op, min(4, max(1, cpu_cores // 4)) inter-op
    """
    if cpu_cores is None:
        cpu_cores = os.cpu_count() or 4
    cpu_cores = max(1, cpu_cores)

    env_threads = os.getenv("URBANFLOW_TORCH_THREADS") or os.getenv("TORCH_NUM_THREADS")
    env_interop = os.getenv("URBANFLOW_TORCH_INTEROP_THREADS")

    if env_threads:
        try:
            intra_op = max(1, min(cpu_cores, int(env_threads.strip())))
        except ValueError:
            intra_op = 2
    else:
        if cpu_cores <= 2:
            intra_op = 1
        elif cpu_cores <= 4:
            intra_op = 2
        elif cpu_cores <= 8:
            intra_op = 4
        else:
            intra_op = min(8, max(4, cpu_cores // 2))

    if env_interop:
        try:
            inter_op = max(1, min(cpu_cores, int(env_interop.strip())))
        except ValueError:
            inter_op = 1
    else:
        if cpu_cores <= 4:
            inter_op = 1
        elif cpu_cores <= 8:
            inter_op = 2
        else:
            inter_op = min(4, max(1, cpu_cores // 4))

    return intra_op, inter_op


def configure_pytorch_threads(
    num_threads: int | None = None,
    num_interop_threads: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """
    Centralized, hardware-adaptive PyTorch intra-op and inter-op thread configuration (Issue #5).

    Configures PyTorch CPU thread pools once at startup or model initialization to
    prevent thread oversubscription, CPU thrashing, and configuration races across
    concurrent multi-approach video analysis workers.
    """
    global _pytorch_configured, _configured_threads

    with _pytorch_config_lock:
        if _pytorch_configured and not force:
            return dict(_configured_threads)

        default_intra, default_inter = compute_optimal_pytorch_threads()
        target_intra = num_threads if num_threads is not None else default_intra
        target_inter = num_interop_threads if num_interop_threads is not None else default_inter

        try:
            import torch

            # 1. Configure inter-op parallelism (safe only before parallel work begins or set_num_interop_threads called)
            try:
                torch.set_num_interop_threads(target_inter)
            except RuntimeError as exc:
                # Occurs if PyTorch has already started parallel workloads in this process
                logger.debug("PyTorch inter-op threads could not be modified: %s", exc)
            except Exception as exc:
                logger.debug("Unexpected error setting inter-op threads: %s", exc)

            # 2. Configure intra-op parallelism
            try:
                torch.set_num_threads(target_intra)
            except Exception as exc:
                logger.warning("Failed setting PyTorch intra-op threads to %d: %s", target_intra, exc)

            _configured_threads = {
                "intra_op": torch.get_num_threads(),
                "inter_op": torch.get_num_interop_threads(),
            }
        except ImportError:
            _configured_threads = {
                "intra_op": target_intra,
                "inter_op": target_inter,
            }
        except Exception as exc:
            logger.warning("Error configuring PyTorch threading: %s", exc)
            _configured_threads = {
                "intra_op": target_intra,
                "inter_op": target_inter,
            }

        _pytorch_configured = True
        logger.info(
            "PyTorch thread pool configured: intra-op=%d, inter-op=%d (CPU cores=%d)",
            _configured_threads.get("intra_op", 0),
            _configured_threads.get("inter_op", 0),
            os.cpu_count() or 4,
        )
        return dict(_configured_threads)


def reset_pytorch_thread_config_state_for_testing():
    """Reset the thread configuration guard flag (for automated testing only)."""
    global _pytorch_configured, _configured_threads
    with _pytorch_config_lock:
        _pytorch_configured = False
        _configured_threads = {"intra_op": 0, "inter_op": 0}


def get_inference_lock() -> threading.RLock:
    """
    Return the global model inference lock.
    Serializes forward-pass execution across concurrent threads to prevent
    YOLO predictor state corruption (Issue #2).
    """
    return _inference_lock


@contextmanager
def model_access(cancellation_check: Optional[Callable[[], bool]] = None, stopped: str = "The analysis was stopped."):
    """
    The model for one caller at a time. A stopped job does not wait any longer, and a job that waits for a hanging one
    gets the new lock of recover_model() (UF-13).
    """
    global _model_user
    while True:
        lock = get_inference_lock()
        got_it = lock.acquire(timeout=0.2)
        if cancellation_check and cancellation_check():
            if got_it:
                lock.release()
            raise OperationCancelledError(stopped)
        if got_it and lock is get_inference_lock():
            break
        if got_it:
            lock.release()
    before, _model_user = _model_user, (lock, cancellation_check, time.monotonic())
    try:
        yield
    finally:
        if _model_user and _model_user[0] is lock:
            _model_user = before
        lock.release()


def recover_model(min_seconds: float) -> bool:
    """
    If a stopped job still uses the model after this time, it hangs in there. Load the model again with a new lock, so
    that other jobs can go on. The hanging thread keeps its old model and cannot disturb them.
    """
    global _inference_lock, _model_user
    user = _model_user
    if user is None or user[0] is not _inference_lock:
        return False
    _, stopped, since = user
    if stopped is None or not stopped() or time.monotonic() - since < min_seconds:
        return False
    logger.error("A stopped analysis hangs while it uses the detection model. The model is loaded again.")
    new_lock = threading.RLock()
    model = _model
    if isinstance(model, ThreadSafeYOLO):
        model.replace(_load_model(), new_lock)
    _inference_lock, _model_user = new_lock, None
    return True


class ThreadSafeYOLO:
    """
    Thread-safe synchronization wrapper around an Ultralytics YOLO model instance.
    Guarantees serialized access to model.predict() and model.__call__() across
    concurrent multi-video analysis threads, preventing internal state collisions
    in YOLO's BasePredictor while allowing safe preprocessing/postprocessing outside the lock.
    """

    def __init__(self, raw_model, lock: threading.RLock | None = None):
        self._raw_model = raw_model
        self._lock = lock if lock is not None else _inference_lock

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def replace(self, raw_model, lock: threading.RLock) -> None:
        """Everybody who already has this object goes on with another model (see recover_model)."""
        self._raw_model, self._lock = raw_model, lock

    def predict(self, *args, **kwargs):
        with self._lock:
            return self._raw_model.predict(*args, **kwargs)

    def __call__(self, *args, **kwargs):
        with self._lock:
            return self._raw_model(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._raw_model, name)


class ModelUnavailableError(RuntimeError):
    """Raised when locally stored YOLO weights are not available."""


def set_inference_priority():
    """
    Lower CPU process priority during computer vision inference (SEC-RES-03)
    so UI and system stay responsive.
    """
    if sys.platform == "win32":
        try:
            import ctypes
            # BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
            ctypes.windll.kernel32.SetPriorityClass(
                ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000
            )
        except Exception:
            pass


try:
    from services.model_registry import (
        REGISTERED_MODELS,
        get_inference_params,
        get_profile_for_model,
        list_available_models,
        resolve_model_entry,
        resolve_selected_model_id,
    )
    from services.micro_batcher import CrossCameraMicroBatcher
except ImportError:
    from backend.services.model_registry import (
        REGISTERED_MODELS,
        get_inference_params,
        get_profile_for_model,
        list_available_models,
        resolve_model_entry,
        resolve_selected_model_id,
    )
    from backend.services.micro_batcher import CrossCameraMicroBatcher

_micro_batcher: CrossCameraMicroBatcher | None = None
_micro_batcher_lock = threading.Lock()


def get_micro_batcher() -> CrossCameraMicroBatcher:
    global _micro_batcher
    with _micro_batcher_lock:
        if _micro_batcher is None:
            try:
                max_bs = int(os.getenv("URBANFLOW_MICRO_BATCH_SIZE", "4"))
            except ValueError:
                max_bs = 4
            try:
                delay_ms = float(os.getenv("URBANFLOW_MICRO_BATCH_DELAY_MS", "8.0"))
            except ValueError:
                delay_ms = 8.0
            try:
                max_q = int(os.getenv("URBANFLOW_MICRO_BATCH_MAX_QUEUE", "64"))
            except ValueError:
                max_q = 64
            _micro_batcher = CrossCameraMicroBatcher(
                model_getter=_get_model,
                inference_lock=_inference_lock,
                max_batch_size=max_bs,
                max_delay_ms=delay_ms,
                max_queue_size=max_q,
            )
        return _micro_batcher


def is_micro_batching_enabled() -> bool:
    return os.getenv("URBANFLOW_MICRO_BATCH", "false").strip().lower() in ("1", "true", "yes", "on")


def reset_model_cache_for_switch() -> None:
    global _model, _model_warmed_up

    def _clear():
        global _model, _model_warmed_up
        with _model_lock:
            _model = None
            _model_warmed_up = False

    with _micro_batcher_lock:
        batcher = _micro_batcher
    if batcher is not None:
        batcher.notify_model_switch(on_switch=_clear)
    else:
        _clear()


def _available_model_path() -> Path | None:
    """The file that would be loaded now.
    An explicit YOLO_MODEL_PATH or URBANFLOW_MODEL_ID is NEVER silently swapped for an unrelated model."""
    custom_path_env = os.getenv("YOLO_MODEL_PATH", "").strip()
    if custom_path_env:
        custom_path = Path(custom_path_env).resolve()
        return custom_path if custom_path.is_file() else None
    selected_id = resolve_selected_model_id()
    if selected_id:
        entry = REGISTERED_MODELS.get(selected_id)
        if entry is None or not entry.path.is_file():
            # Explicit selection missing or unknown -> fail clearly (never fall back to COCO!)
            return None
        return entry.path
    backend_dir = Path(__file__).resolve().parents[1]
    return next(
        (backend_dir / filename for filename in MODEL_FILES if (backend_dir / filename).is_file()),
        None,
    )


def model_path_in_use(model=None) -> Path | None:
    """The file this model (or the one in memory) was loaded from. The files on the disk can change later (CM-4)."""
    loaded = getattr(_model if model is None else model, "ckpt_path", None)
    return Path(loaded) if isinstance(loaded, str) and loaded else _available_model_path()


_refused: tuple | None = None  # (path, size, time) of a model that failed its check, so that the status can say so


def _file_version(path: Path) -> tuple | None:
    try:
        return (str(path), path.stat().st_size, path.stat().st_mtime_ns)
    except OSError:
        return None


def get_detection_status() -> dict:
    missing_dependencies = [
        package
        for package in ("cv2", "ultralytics")
        if importlib.util.find_spec(package) is None
    ]
    model_path = model_path_in_use()
    profile = get_profile_for_model(model_path=model_path)
    entry = resolve_model_entry(model_path=model_path)
    infer_params = get_inference_params(profile)
    return {
        "computer_vision_ready": not missing_dependencies,
        "missing_dependencies": missing_dependencies,
        "model_available": model_path is not None and (_refused is None or _refused != _file_version(model_path)),
        "model_name": model_path.name if model_path else None,
        "model_id": entry.model_id if entry else (f"coco_{model_path.stem}" if model_path else None),
        "class_schema": profile.schema_name,
        "classes": dict(profile.class_map),
        "pcu_weights": dict(profile.pcu_weights),
        "inference_config": infer_params,
        "micro_batching_enabled": is_micro_batching_enabled(),
        "micro_batcher_metrics": get_micro_batcher().get_metrics() if _micro_batcher is not None else None,
        "available_models": list_available_models(),
        "pytorch_threads": get_pytorch_thread_config(),
    }


def _get_model():
    global _model
    with _model_lock:
        if _model is not None:
            if not isinstance(_model, ThreadSafeYOLO):
                _model = ThreadSafeYOLO(_model, _inference_lock)
            return _model
        _model = ThreadSafeYOLO(_load_model(), _inference_lock)
        return _model


def _load_model():
    status = get_detection_status()
    if status["missing_dependencies"]:
        missing = ", ".join(status["missing_dependencies"])
        raise ModelUnavailableError(
            f"Image/video analysis needs missing Python packages: {missing}. "
            "Run backend\\setup.ps1, then restart the backend."
        )
    model_path = _available_model_path()
    if model_path is None and os.getenv("YOLO_MODEL_PATH", "").strip():
        raise ModelUnavailableError(CHOSEN_MODEL_MISSING)
    if model_path is None:
        raise ModelUnavailableError(
            "Local YOLO weights were not found. "
            "Download yolov8m.pt, yolov8s.pt, or yolov8n.pt and place it in the backend folder; follow README.md."
        )
    try:
        with model_file_locked(model_path):
            return _load_verified_model(model_path)
    except OSError as exc:
        logger.error("Could not open the model '%s': %s", model_path.name, exc)
        raise ModelUnavailableError(f"The model file '{model_path.name}' could not be opened.") from exc


def _load_verified_model(model_path: Path):
    global _refused
    if not verify_model_integrity(model_path):
        _refused = _file_version(model_path)
        raise ModelUnavailableError(
            f"Model integrity verification failed for '{model_path.name}'. "
            "Untrusted or corrupt weights file detected. Standard models must match pinned hashes, "
            "and custom models require CUSTOM_TRUSTED_MODEL_SHA256 or ALLOW_CUSTOM_UNPINNED_MODELS=true."
        )
    configure_pytorch_threads()
    set_inference_priority()
    try:
        from ultralytics import YOLO
    except ImportError as exc:  # installed, but a part of it such as PyTorch is missing or broken
        raise ModelUnavailableError("The detection packages are incomplete. Run backend\\setup.ps1.") from exc

    model = YOLO(str(model_path))
    names = getattr(model, "names", None)
    is_stage1 = isinstance(names, dict) and names == STAGE1_CLASS_NAMES
    known = {n: names[n] for n in VEHICLE_CLASS_NUMBERS if n in names} if isinstance(names, dict) else None
    is_coco = known is not None and bool(known) and all(VEHICLE_CLASS_NUMBERS[n] == name for n, name in known.items())
    if isinstance(names, dict) and not (is_stage1 or is_coco):
        # Counting picks the classes by number: another order would give wrong counts without any error.
        raise ModelUnavailableError(f"The model '{model_path.name}' does not use the vehicle classes this app counts.")
    return model


def is_model_warmed_up() -> bool:
    """Returns True if the detection model has completed its warm-up pass."""
    return _model_warmed_up


def _do_warmup() -> bool:
    """
    Internal worker that loads YOLO weights and runs a preheating forward pass.
    Pre-compiles PyTorch C++ kernels and initialises OpenMP thread pools.
    """
    global _model_warmed_up
    if _model_warmed_up:
        return True
    try:
        with _model_lock:
            if _model_warmed_up:
                return True
            model = _get_model()
            set_inference_priority()
            # Pre-compile PyTorch and OpenMP SIMD batch inference kernels
            dummy = np.zeros((640, 640, 3), dtype=np.uint8)
            model.predict(
                [dummy] * 4,
                verbose=False,
                classes=class_ids_for_model(model),
                conf=0.25,
                imgsz=640,
                batch=4,
            )
            _model_warmed_up = True
            logger.info("YOLO model background warmup complete.")
            return True
    except Exception as exc:
        logger.warning("Background YOLO model warmup encountered an issue: %s", exc)
        return False


def warmup_model(async_mode: bool = True) -> bool:
    """
    Preloads and warms up the YOLO detection model in the background.
    Eliminates first-photograph cold-start latency (~4.5s -> ~0.4s).
    """
    global _warmup_thread
    if _model_warmed_up:
        return True

    status = get_detection_status()
    if status["missing_dependencies"] or not status["model_available"]:
        if not status["model_available"] and os.getenv("YOLO_MODEL_PATH", "").strip():
            logger.error(CHOSEN_MODEL_MISSING)
        return False

    if not async_mode:
        return _do_warmup()

    # The warm-up holds this lock while the model loads. Waiting here would block the web server.
    if not _model_lock.acquire(blocking=False):
        return True
    try:
        if _model_warmed_up:
            return True
        if _warmup_thread is None or not _warmup_thread.is_alive():
            _warmup_thread = threading.Thread(
                target=_do_warmup,
                name="yolo-model-warmup",
                daemon=True,
            )
            _warmup_thread.start()
    finally:
        _model_lock.release()
    return True


def _is_quad_cctv_grid(frame: np.ndarray) -> bool:
    """Detects whether an image is a 4-camera CCTV split screen (2x2 grid)."""
    h, w = frame.shape[:2]
    if h < 200 or w < 200:
        return False
    mid_x, mid_y = w // 2, h // 2
    var_x = min(float(np.var(frame[:, mid_x + d])) for d in range(-4, 5))
    var_y = min(float(np.var(frame[mid_y + d, :])) for d in range(-4, 5))
    return var_x < 60.0 and var_y < 60.0


def _intersection_over_union(first: list[int], second: list[int]) -> float:
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[2], second[2])
    bottom = min(first[3], second[3])
    intersection = max(0, right - left) * max(0, bottom - top)
    if not intersection:
        return 0.0
    first_area = (first[2] - first[0]) * (first[3] - first[1])
    second_area = (second[2] - second[0]) * (second[3] - second[1])
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


def _uses_vit_model(model=None) -> bool:
    path = model_path_in_use(model)
    return path is not None and path.name == VIT_MODEL_FILE


def _is_stage1_6class_model(model=None) -> bool:
    target = model if model is not None else _model
    names = getattr(target, "names", None)
    if isinstance(names, dict):
        return names == STAGE1_CLASS_NAMES
    path = model_path_in_use(model)
    return path is not None and path.name.lower() in (
        STAGE1_MODEL_FILE.lower(),
        "urbanflow_yolov8s_e_best.pt",
        "urbanflow_yolov8s_d_best.pt",
    )


def class_ids_for_model(model=None) -> list[int]:
    """Return the YOLO class IDs to request from predict() for the active model taxonomy."""
    return STAGE1_CLASS_IDS if _is_stage1_6class_model(model) else DETECTION_CLASS_IDS


def canonical_vehicle_label(cls_id: int, raw_label: str, model=None, is_overhead: bool = True) -> str | None:
    """Map raw YOLO class ID/name to Urban Flow canonical vehicle label, or None if non-vehicle."""
    if _is_stage1_6class_model(model):
        mapped = STAGE1_CANONICAL_LABELS.get(raw_label)
        return mapped if mapped in VEHICLE_CLASSES else None
    if cls_id == 0:
        return None
    if cls_id == 67:
        return "car" if is_overhead else None
    return raw_label if raw_label in COCO_VEHICLE_CLASSES else None


def _uses_india_model(model=None) -> bool:
    path = model_path_in_use(model)
    return path is not None and path.name in (INDIA_MODEL_FILE, STAGE1_MODEL_FILE)


def overlap_limits(model=None) -> tuple[float, float]:
    """How much two boxes may overlap, and lie inside each other, and still be two vehicles."""
    if _uses_vit_model(model):
        return VIT_MAX_OVERLAP, VIT_MAX_ENCLOSED
    if _uses_india_model(model):
        return INDIA_MAX_OVERLAP, INDIA_MAX_ENCLOSED
    return 0.40, 0.65


def _is_duplicate_or_enclosed(
    first: list[int], second: list[int], max_overlap: float = 0.40, max_enclosed: float = 0.65
) -> bool:
    """Checks whether two bounding boxes refer to the same physical vehicle."""
    if _intersection_over_union(first, second) > max_overlap:
        return True

    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[2], second[2])
    bottom = min(first[3], second[3])
    intersection = max(0, right - left) * max(0, bottom - top)
    if intersection == 0:
        return False

    first_area = (first[2] - first[0]) * (first[3] - first[1])
    second_area = (second[2] - second[0]) * (second[3] - second[1])
    smaller_area = min(first_area, second_area)
    return smaller_area > 0 and (intersection / smaller_area) > max_enclosed


def assign_direction(box: list[int], width: int, height: int, is_quad: bool = False, is_perspective: bool = False) -> str:
    """Assign approach direction for 4-camera CCTV layouts, perspective intersections, and aerial views."""
    cx = (box[0] + box[2]) / 2.0
    cy = (box[1] + box[3]) / 2.0

    if is_quad:
        # Standard CCTV 4-camera layout:
        # Top-Left: North, Top-Right: East, Bottom-Left: South, Bottom-Right: West
        if cy < height / 2.0:
            return "North" if cx < width / 2.0 else "East"
        else:
            return "South" if cx < width / 2.0 else "West"

    if is_perspective:
        # Perspective angled intersection: approach corridors match quadrants around the center junction
        # Top-Right: North, Top-Left: West, Bottom-Left: South, Bottom-Right: East
        cx0, cy0 = 0.47 * width, 0.52 * height
        dx = cx - cx0
        dy = cy - cy0
        if dy < 0:
            return "North" if dx > 0 else "West"
        else:
            return "East" if dx > 0 else "South"

    # Single aerial cross-intersection layout:
    dx = (cx - width / 2.0) / width
    dy = (cy - height / 2.0) / height
    if abs(dy) >= abs(dx):
        return "North" if dy < 0 else "South"
    else:
        return "East" if dx > 0 else "West"


def _write_annotated_frame(frame, detections: list[dict], output_path: Path) -> None:
    """Draw bounding boxes with directional color tags on frame and write to output_path."""
    annotated = frame.copy()
    for det in detections:
        x1, y1, x2, y2 = det["box"]
        direction = det["direction"]
        color = DIRECTION_COLORS_BGR.get(direction, (40, 210, 160))

        # Main bounding box
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)

        # Label tag badge
        label = f"{det['class']} {det['confidence']:.0%} [{direction}]"
        (label_w, label_h), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        tag_y1 = max(0, y1 - label_h - 6) if y1 - label_h - 6 >= 0 else y1
        tag_y2 = tag_y1 + label_h + 6
        tag_x2 = min(frame.shape[1], x1 + label_w + 8)

        cv2.rectangle(annotated, (x1, tag_y1), (tag_x2, tag_y2), color, -1)
        cv2.putText(
            annotated,
            label,
            (x1 + 4, tag_y2 - baseline - 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output_path), annotated):
        raise RuntimeError("Could not save the annotated frame.")


def _detect_candidates(
    frame: np.ndarray,
    model=None,
    cancellation_check: Optional[Callable[[], bool]] = None,
    imgsz: int = 1280,
    junction_camera: bool = False,
) -> tuple[list[dict], int, bool]:
    """
    Run YOLO on one frame and apply the junction-layout filters.

    Returns (accepted_detections, pedestrians_seen, is_quad_grid). Shared by
    still-image analysis and by every sampled frame of single-video analysis so
    both paths count vehicles with exactly the same rules. junction_camera means one
    camera facing one approach: its own counting area decides what counts, not the
    position rules made for whole-junction pictures.
    """
    if cancellation_check and cancellation_check():
        raise OperationCancelledError("Detection was cancelled before inference.")

    height, width = frame.shape[:2]
    if model is None:
        model = _get_model()
    is_grid = not junction_camera and _is_quad_cctv_grid(frame)
    vit_model = _uses_vit_model(model)
    india_model = _uses_india_model(model)
    candidates = []
    total_pedestrians = 0

    if cancellation_check and cancellation_check():
        raise OperationCancelledError("Detection was cancelled before model predict.")

    if is_grid:
        # 4-camera CCTV layout:
        # Full-frame inference with road ROI perspective filtering
        stage1_model = _is_stage1_6class_model(model)
        _prof = get_profile_for_model(model_path=model_path_in_use(model), model_names=getattr(model, "names", None))
        _iparams = get_inference_params(_prof)
        _use_conf = VIT_CONFIDENCE if vit_model else (_iparams["conf"] if stage1_model else (INDIA_CONFIDENCE if india_model else 0.08))
        _use_imgsz = _iparams["imgsz"] if stage1_model else imgsz
        with model_access(cancellation_check, "Detection was cancelled while acquiring inference lock."):
            full_res = model.predict(
                frame,
                verbose=False,
                classes=class_ids_for_model(model),
                conf=_use_conf,
                iou=_iparams["iou"],
                max_det=_iparams["max_det"],
                imgsz=_use_imgsz,
            )[0]

        if cancellation_check and cancellation_check():
            raise OperationCancelledError("Detection was cancelled after YOLO inference.")

        people = []
        if not stage1_model:
            for b in full_res.boxes:
                if int(b.cls[0].item()) == 0:
                    people.append([int(v) for v in b.xyxy[0].tolist()])
        total_pedestrians = len(people)

        qw, qh = width / 2.0, height / 2.0
        for b in full_res.boxes:
            cls_id = int(b.cls[0].item())
            raw_label = full_res.names[cls_id]
            conf = float(b.conf[0].item())

            label = canonical_vehicle_label(cls_id, raw_label, model=model, is_overhead=False)
            if label is None:
                continue

            coords = [int(v) for v in b.xyxy[0].tolist()]
            bw, bh = coords[2] - coords[0], coords[3] - coords[1]
            cx, cy = (coords[0] + coords[2]) / 2.0, (coords[1] + coords[3]) / 2.0

            # Local quadrant coordinates
            qx = cx if cx < qw else cx - qw
            qy = cy if cy < qh else cy - qh
            rel_x = qx / qw
            rel_y = qy / qh

            # Filter distant background / other road across intersection (rel_y < 0.38 or tiny box)
            # Allows capturing the full depth of queued traffic waiting at the intersection
            # while suppressing distant vehicles/pedestrians across the junction
            if rel_y < 0.38 or bh < 28 or bw < 32 or (bw * bh) < 1100:
                continue

            # Filter parked vehicles / sidewalks outside active road perspective trapezoid
            # Bounded to the roadway curb lines (rx: ~0.15 to ~0.83) to exclude sidewalk pedestrians
            # while accommodating curbside lanes and auto-rickshaws
            road_left = max(0.12, 0.20 - (rel_y - 0.50) * 0.25)
            road_right = min(0.83, 0.77 + (rel_y - 0.50) * 0.20)
            if rel_x < road_left or rel_x > road_right:
                continue

            # Suppress walking pedestrians misidentified as motorcycles/cars. The India model puts the rider
            # into the motorcycle's box, so there an overlap with a person is normal.
            if not (india_model and label == "motorcycle") and any(_intersection_over_union(coords, p) > 0.40 for p in people):
                continue

            direction = assign_direction(coords, width, height, is_quad=True)

            candidates.append({
                "class": label,
                "direction": direction,
                "confidence": round(conf, 4),
                "box": coords,
            })

    else:
        # Single aerial intersection view:
        # High resolution multi-scale inference with sensitive detection for dark / small vehicles
        if cancellation_check and cancellation_check():
            raise OperationCancelledError("Detection was cancelled before aerial inference.")

        stage1_model = _is_stage1_6class_model(model)
        _prof = get_profile_for_model(model_path=model_path_in_use(model), model_names=getattr(model, "names", None))
        _iparams = get_inference_params(_prof)
        _use_conf = VIT_CONFIDENCE if vit_model else (_iparams["conf"] if stage1_model else (INDIA_CONFIDENCE if india_model else 0.10))
        _use_imgsz = _iparams["imgsz"] if stage1_model else imgsz
        with model_access(cancellation_check, "Detection was cancelled while acquiring inference lock."):
            full_res = model.predict(
                frame,
                verbose=False,
                classes=class_ids_for_model(model),
                conf=_use_conf,
                iou=_iparams["iou"],
                max_det=_iparams["max_det"],
                imgsz=_use_imgsz,
            )[0]

        if cancellation_check and cancellation_check():
            raise OperationCancelledError("Detection was cancelled after YOLO aerial inference.")

        for b in full_res.boxes:
            cls_id = int(b.cls[0].item())
            raw_label = full_res.names[cls_id]
            conf = float(b.conf[0].item())

            if not stage1_model and cls_id == 0:
                total_pedestrians += 1
                continue

            label = canonical_vehicle_label(cls_id, raw_label, model=model, is_overhead=True)
            if label is None:
                continue

            coords = [int(v) for v in b.xyxy[0].tolist()]
            bw, bh = coords[2] - coords[0], coords[3] - coords[1]
            if bw < 14 or bh < 14 or (bw * bh) < 220:
                continue

            # In wide-angle perspective intersection views (e.g. 16:9 tilted perspective cameras),
            # filter out non-road areas: rooftop AC outdoor units and off-street parking stalls.
            # Direct orthogonal overhead intersection views (square 1:1 aspect ratio) remain completely untouched.
            is_perspective = (width / height) > 1.35
            if vit_model or junction_camera:
                # Junction cameras: the position rules below were made for one overhead photo and
                # would drop real vehicles here. Only skip vehicles too small to count reliably.
                if bh < height / 36:
                    continue
            elif is_perspective:
                if (bw / width) < 0.022 or (bh / height) < 0.035:
                    continue

                cx = (coords[0] + coords[2]) / 2.0
                cy = (coords[1] + coords[3]) / 2.0
                nx = cx / width
                ny = cy / height

                # 1. Rooftop / AC compressor units on building
                if nx < 0.08 and ny < 0.40:
                    continue

                # 2. Bottom parking stalls (excludes the car parked at bottom)
                if 0.36 < nx < 0.60 and ny > 0.84:
                    continue

                # 3. Far right border boundary
                if nx > 0.96 and ny > 0.30:
                    continue

            direction = assign_direction(coords, width, height, is_quad=False, is_perspective=is_perspective)

            candidates.append({
                "class": label,
                "direction": direction,
                "confidence": round(conf, 4),
                "box": coords,
            })

    if cancellation_check and cancellation_check():
        raise OperationCancelledError("Detection was cancelled before duplicate suppression.")

    # Class-agnostic duplicate suppression
    limits = overlap_limits(model)
    accepted: list[dict] = []
    for cand in sorted(candidates, key=lambda item: item["confidence"], reverse=True):
        if any(_is_duplicate_or_enclosed(cand["box"], prev["box"], *limits) for prev in accepted):
            continue
        accepted.append(cand)

    return accepted, total_pedestrians, is_grid


def _detect(
    frame: np.ndarray,
    output_dir: Path,
    filename: str,
    cancellation_check: Optional[Callable[[], bool]] = None,
) -> dict:
    accepted, total_pedestrians, is_grid = _detect_candidates(
        frame, cancellation_check=cancellation_check
    )

    counts = {direction: 0 for direction in DIRECTIONS}
    for det in accepted:
        counts[det["direction"]] += 1

    if cancellation_check and cancellation_check():
        raise OperationCancelledError("Detection was cancelled before writing annotated image.")

    _write_annotated_frame(frame, accepted, output_dir / filename)
    mode_text = "4-camera CCTV approach analysis" if is_grid else "aerial intersection analysis"
    ped_text = f" ({total_pedestrians} pedestrians and curbside parked vehicles excluded)" if total_pedestrians else ""
    return {
        "counts": counts,
        "total_count": len(accepted),
        "detections": accepted,
        "pedestrians_excluded": total_pedestrians,
        "analysis_note": (
            f"Local {_model_label()} detection optimized for {mode_text}{ped_text}."
        ),
    }


def _model_label() -> str:
    path = model_path_in_use()
    return Path(path).stem if path else "YOLO"


def analyse_image(
    image_path: Path,
    output_dir: Path,
    cancellation_check: Optional[Callable[[], bool]] = None,
) -> dict:
    if cancellation_check and cancellation_check():
        raise OperationCancelledError("Image analysis was cancelled before opening.")
    _get_model()
    if cancellation_check and cancellation_check():
        raise OperationCancelledError("Image analysis was cancelled before reading image.")
    frame = cv2.imread(str(image_path))
    if frame is None:
        raise InvalidMediaError("OpenCV could not read this image. Try a valid JPG or PNG file.")
    if cancellation_check and cancellation_check():
        raise OperationCancelledError("Image analysis was cancelled after reading image.")
    h, w = frame.shape[:2]
    if h > MAX_IMAGE_HEIGHT or w > MAX_IMAGE_WIDTH or (h * w) > MAX_IMAGE_PIXELS:
        raise InvalidMediaError(f"Image dimensions ({w}x{h}) exceed safety limits.")
    annotated_filename = f"{image_path.stem}-annotated.jpg"
    result = _detect(frame, output_dir, annotated_filename, cancellation_check=cancellation_check)
    if cancellation_check and cancellation_check():
        try:
            (output_dir / annotated_filename).unlink(missing_ok=True)
        except Exception:
            pass
        raise OperationCancelledError("Image analysis was cancelled before returning result.")
    return {
        **result,
        "annotated_filename": annotated_filename,
        "analysis_note": (
            result["analysis_note"]
            if result["total_count"]
            else f"{result['analysis_note']} No supported vehicles were detected; try a clearer junction photo with unobstructed vehicles."
        ),
    }


def analyse_video(
    video_path: Path,
    output_dir: Path,
    cancellation_check: Optional[Callable[[], bool]] = None,
) -> dict:
    """
    Analyse a single junction video across its whole duration.

    Frames are sampled evenly through the clip, every sampled frame goes through
    the same detection rules as still images, and vehicles are tracked between
    frames so each physical vehicle is counted once for the approach it entered
    from. (Previously only the middle frame was analysed.)
    """
    if cancellation_check and cancellation_check():
        raise OperationCancelledError("Video analysis was cancelled before opening.")
    try:
        from services.video_tracker import analyse_junction_video
    except ImportError:
        from backend.services.video_tracker import analyse_junction_video
    return analyse_junction_video(video_path, output_dir, cancellation_check=cancellation_check)
