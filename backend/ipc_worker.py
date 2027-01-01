# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

from __future__ import annotations

import collections
import concurrent.futures
import contextlib
import hmac
import json
import logging
import os
import queue
import shutil
import sys
import math
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

# Add backend directory to path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from services.cpu_speed import use_full_cpu_speed

use_full_cpu_speed()  # before the slow imports below

try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except Exception:
    pass

from security_config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_VIDEO_EXTENSIONS,
    GLOBAL_STORAGE_MANAGER,
    MAX_JUNCTION_NAME_LENGTH,
    MAX_STORAGE_BYTES,
    MAX_UPLOAD_SIZE_BYTES,
    MAX_VIDEO_UPLOAD_SIZE_BYTES,
    MAX_VEHICLE_COUNT,
    OperationCancelledError,
    cleanup_storage,
    is_real_folder,
    is_strong_token,
    open_report,
    sanitize_junction_name,
    save_report_atomic,
    secure_file_permissions,
    validate_image_file,
    validate_video_file,
    verify_magic_bytes,
)

if (BASE_DIR / ".env").is_file():
    secure_file_permissions(BASE_DIR / ".env")
from pydantic import BaseModel, ValidationError

from services.analysis_jobs import GIVE_UP_SECONDS, JobLimits, _number
from services.detection import (
    ModelUnavailableError,
    analyse_image,
    analyse_video,
    configure_pytorch_threads,
    get_detection_status,
    recover_model,
    warmup_model,
)
from services.media_metadata import remove_private_metadata
from services.video_tracker import (
    analyse_multi_directional_videos,
    load_camera_geometry,
    save_approach_zone,
)
from services.camera_health import CAMERA_MONITOR, assess_frame
from services.vit_camera import CameraCheckInput, CameraZoneInput, PictureError, count_in_zone, parse_zone, read_picture
from services.vit_controller import VitControlInput, control_network
from services.worker_threads import start_worker
from services.planning import (
    DEFAULT_ALL_RED_SECONDS,
    DEFAULT_GREEN_BUDGET,
    DEFAULT_YELLOW_SECONDS,
    DIRECTIONS,
    create_signal_plan,
    whole_seconds,
)

UPLOAD_DIR = BASE_DIR / "uploads"
REPORT_DIR = BASE_DIR / "reports"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)
if is_real_folder(UPLOAD_DIR):
    secure_file_permissions(UPLOAD_DIR)  # new uploads and pictures inherit it: only for the current user

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
LOGGER = logging.getLogger("ipc_worker")


def _save_report(report: dict) -> dict:
    return save_report_atomic(report, REPORT_DIR, source_channel="ipc")


def _validate_counts(counts: dict) -> dict[str, int]:
    if not isinstance(counts, dict) or set(counts.keys()) != set(DIRECTIONS):
        raise ValueError("Provide counts for North, South, East, and West.")
    cleaned = {}
    for d in DIRECTIONS:
        val = counts.get(d)
        if isinstance(val, bool):
            raise ValueError(f"Vehicle count for {d} cannot be a boolean.")
        if not isinstance(val, int) or val < 0:
            raise ValueError(f"Vehicle count for {d} must be a non-negative integer.")
        if val > MAX_VEHICLE_COUNT:
            raise ValueError(f"Vehicle count for {d} exceeds maximum limit of {MAX_VEHICLE_COUNT}.")
        cleaned[d] = val
    return cleaned


def handle_health(data: dict) -> dict:
    warmup_model(async_mode=True)
    det = get_detection_status()
    return {
        "app": "urban_flow",
        "author": "Urban Flow",
        "copyright": "Copyright (c) 2026 Urban Flow. All rights reserved.",
        "status": "ok",
        "computer_vision_ready": det["computer_vision_ready"],
        "missing_dependencies": det.get("missing_dependencies", []),
        "model_available": det["model_available"],
        "model_name": det.get("model_name"),
        "model_id": det.get("model_id"),
        "class_schema": det.get("class_schema"),
        "classes": det.get("classes"),
        "pcu_weights": det.get("pcu_weights"),
        "inference_config": det.get("inference_config"),
        "micro_batching_enabled": det.get("micro_batching_enabled"),
        "micro_batcher_metrics": det.get("micro_batcher_metrics"),
        "available_models": det.get("available_models"),
        "privacy_mode": "local_default",
        "storage": GLOBAL_STORAGE_MANAGER.get_status(),
    }


def handle_copyright(data: dict) -> dict:
    return {
        "project": "Urban Flow",
        "author": "Urban Flow",
        "email": "aggarwalharsh663@gmail.com",
        "copyright": "Copyright (c) 2026 Urban Flow. All rights reserved.",
        "license": "Urban Flow Proprietary License - Irrevocable Contributor IP Assignment",
        "terms": "All additions, modifications, or contributed files automatically vest sole copyright in Urban Flow.",
    }


def handle_simulate(data: dict) -> dict:
    counts = _validate_counts(data.get("counts", {}))
    raw_name = data.get("junction_name") or "Demo Junction"
    junction_name = sanitize_junction_name(raw_name)
    green_budget = max(40, min(600, whole_seconds(data.get("green_budget", DEFAULT_GREEN_BUDGET), "green_budget")))
    yellow_seconds = max(1, min(10, whole_seconds(data.get("yellow_seconds", DEFAULT_YELLOW_SECONDS), "yellow_seconds")))
    all_red_seconds = max(0, min(10, whole_seconds(data.get("all_red_seconds", DEFAULT_ALL_RED_SECONDS), "all_red_seconds")))

    report = create_signal_plan(
        counts,
        junction_name=junction_name,
        source="simulated",
        green_budget=green_budget,
        yellow_seconds=yellow_seconds,
        all_red_seconds=all_red_seconds,
    )
    return _save_report(report)


def handle_calculate_signal_plan(data: dict) -> dict:
    counts = _validate_counts(data.get("counts", {}))
    raw_name = data.get("junction_name") or "Demo Junction"
    junction_name = sanitize_junction_name(raw_name)
    green_budget = max(40, min(600, whole_seconds(data.get("green_budget", DEFAULT_GREEN_BUDGET), "green_budget")))
    yellow_seconds = max(1, min(10, whole_seconds(data.get("yellow_seconds", DEFAULT_YELLOW_SECONDS), "yellow_seconds")))
    all_red_seconds = max(0, min(10, whole_seconds(data.get("all_red_seconds", DEFAULT_ALL_RED_SECONDS), "all_red_seconds")))

    report = create_signal_plan(
        counts,
        junction_name=junction_name,
        green_budget=green_budget,
        yellow_seconds=yellow_seconds,
        all_red_seconds=all_red_seconds,
    )
    return _save_report(report)


# --- Safe File Handling & Source Protection (Issue #1) ---
WINDOWS_RESERVED_DEVICE_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})


# Folders the running engine may read media from. main() sets it to the upload folder, where the desktop app
# has saved the user's file (UF-02). None means that this module is used as a library.
APPROVED_SOURCE_DIRS: Optional[tuple[Path, ...]] = None


def _require_approved_source(raw_path: Path) -> None:
    """Refuse files outside the approved folders and links, with one answer that does not tell whether a file exists."""
    if APPROVED_SOURCE_DIRS is None:
        return
    try:
        resolved = raw_path.resolve(strict=True)
        approved = not raw_path.is_symlink() and any(resolved.parent == d.resolve() for d in APPROVED_SOURCE_DIRS)
    except OSError:
        approved = False
    if not approved:
        raise PermissionError("The file is not an approved upload.")


def validate_source_path(file_path_str: str) -> Path:
    """
    Validate that file_path_str is a safe, existing, readable filesystem path.
    Rejects non-strings, empty paths, null bytes, Windows reserved devices,
    missing files, and non-regular files.
    """
    if not file_path_str or not isinstance(file_path_str, str):
        raise ValueError("file_path is required for analysis.")

    if "\0" in file_path_str:
        raise ValueError("Invalid file path: null characters detected.")

    try:
        raw_path = Path(file_path_str)
    except Exception as exc:
        raise ValueError(f"Invalid filesystem path: {exc}") from exc

    if raw_path.stem.upper() in WINDOWS_RESERVED_DEVICE_NAMES:
        raise ValueError(f"Invalid file path: reserved device name '{raw_path.stem}'.")

    _require_approved_source(raw_path)

    try:
        resolved = raw_path.resolve(strict=True)
    except FileNotFoundError:
        raise FileNotFoundError(f"Source file not found: {file_path_str}")
    except PermissionError as exc:
        raise PermissionError(f"Permission denied accessing source file: {file_path_str}") from exc
    except OSError as exc:
        raise ValueError(f"Cannot access source file path: {exc}") from exc

    if not resolved.is_file():
        raise ValueError(f"Specified path is not a regular file: {file_path_str}")

    return resolved


def is_application_owned(path: Path) -> bool:
    """
    Check if a path is an internal application-owned file inside UPLOAD_DIR.
    A path is application-owned ONLY if:
    1. It exists as a regular file.
    2. Its canonical resolved path is strictly within UPLOAD_DIR.
    3. It is not a symlink pointing outside UPLOAD_DIR.
    """
    try:
        if not path or not path.is_file():
            return False
        resolved = path.resolve(strict=True)
        return resolved.is_relative_to(UPLOAD_DIR.resolve()) and not path.is_symlink()
    except Exception:
        return False


def safe_copy_to_upload_dir(
    src_path: Path,
    max_size_bytes: int = MAX_UPLOAD_SIZE_BYTES,
    cancellation_check: Optional[callable] = None,
) -> tuple[Path, str]:
    """
    Safely copy a source file into UPLOAD_DIR using an application-generated UUID name.

    Safety guarantees:
    - Original file src_path is opened read-only and is NEVER modified, moved, or deleted.
    - Pre-verifies available disk space before initiating the copy.
    - Writes to an isolated staging file (staging_<uuid>.tmp) inside UPLOAD_DIR.
    - Performs buffered chunk streaming (1 MB chunks) to protect against memory spikes.
    - Enforces maximum size bounds during transfer.
    - Flushes and fsyncs data to disk before atomic rename.
    - Cleans up partial staging files immediately if interrupted, cancelled, or on error.
    - Uses atomic replace to finalize to the destination path.
    - Applies restricted permissions (0o600 / owner read-write) to the destination.
    - Returns (dest_path, filename).
    """
    if not src_path or not src_path.is_file():
        raise FileNotFoundError(f"Source file not found: {src_path}")

    stat_info = src_path.stat()
    file_size = stat_info.st_size
    if file_size > max_size_bytes:
        raise ValueError(f"File exceeds maximum allowed size of {max_size_bytes // (1024 * 1024)} MB.")
    if file_size == 0:
        raise ValueError("Uploaded file is empty.")

    # Check available storage on disk (require file_size + 10MB safety cushion)
    disk_usage = shutil.disk_usage(UPLOAD_DIR)
    required_space = file_size + (10 * 1024 * 1024)
    if disk_usage.free < required_space:
        raise OSError(
            f"Insufficient disk space in upload storage: {disk_usage.free} bytes free, "
            f"{required_space} bytes required."
        )

    suffix = src_path.suffix.lower()
    dest_uuid = uuid.uuid4().hex
    filename = f"{dest_uuid}{suffix}"
    dest_path = UPLOAD_DIR / filename
    while dest_path.exists():
        dest_uuid = uuid.uuid4().hex
        filename = f"{dest_uuid}{suffix}"
        dest_path = UPLOAD_DIR / filename

    staging_path = UPLOAD_DIR / f"staging_{dest_uuid}.tmp"
    copied_bytes = 0

    try:
        if cancellation_check and cancellation_check():
            raise OperationCancelledError("Operation was cancelled before copying commenced.")

        with open(src_path, "rb") as fsrc, open(staging_path, "xb") as fdst:
            while True:
                if cancellation_check and cancellation_check():
                    raise OperationCancelledError("File copying was cancelled.")
                chunk = fsrc.read(1024 * 1024)  # 1 MB chunk
                if not chunk:
                    break
                copied_bytes += len(chunk)
                if copied_bytes > max_size_bytes:
                    raise ValueError(
                        f"File exceeds maximum allowed size of {max_size_bytes // (1024 * 1024)} MB."
                    )
                fdst.write(chunk)
            fdst.flush()
            os.fsync(fdst.fileno())

        # Verify copied size matches source size
        if copied_bytes != file_size:
            raise IOError(
                f"Copy verification failed: expected {file_size} bytes, wrote {copied_bytes} bytes."
            )

        # Only the copy is changed: place, time and device do not belong into the app's folder (UF-20)
        remove_private_metadata(staging_path, suffix)
        secure_file_permissions(staging_path)

        # Atomic finalization
        staging_path.replace(dest_path)
        return dest_path, filename

    except Exception:
        staging_path.unlink(missing_ok=True)
        raise


LIMITS = JobLimits.from_env()  # the same limits as in the HTTP API (UF-11)
APP_GONE = threading.Event()  # nobody is left who could use a result (UF-13)
ANALYSES = {"analyse-image": "image", "analyse-video": "video", "analyse-multi-video": "multi_video"}


class AnalysisTimeoutError(ValueError):
    """The text is for the user."""


@contextlib.contextmanager
def _time_limit(kind: str, req_id: Optional[str]):
    """Gives the cancellation check of one analysis. It also stops the work when the time is over."""
    seconds = LIMITS.timeout_for(kind)
    deadline = time.monotonic() + seconds

    def cancelled() -> bool:
        return APP_GONE.is_set() or is_request_cancelled(req_id)

    if cancelled():
        raise OperationCancelledError("The request was cancelled before its work began.")
    try:
        yield lambda: cancelled() or time.monotonic() > deadline
    except OperationCancelledError as exc:
        if cancelled() or time.monotonic() <= deadline:
            raise
        raise AnalysisTimeoutError(f"The analysis timed out after {seconds:g} seconds. Try a shorter video.") from exc


def handle_analyse(data: dict, video: bool = False, req_id: Optional[str] = None) -> dict:
    with _time_limit("video" if video else "image", req_id) as stopped:
        return _analyse(data, video, req_id, stopped)


def handle_analyse_multi_video(data: dict, req_id: Optional[str] = None) -> dict:
    with _time_limit("multi_video", req_id) as stopped:
        return _analyse_multi_video(data, req_id, stopped)


def _analyse(data: dict, video: bool, req_id: Optional[str], cancel_fn: Callable[[], bool]) -> dict:
    file_path_str = data.get("file_path")
    src_path = validate_source_path(file_path_str)

    # Enforce maximum upload size before reading/copying (Finding 4, 12)
    file_size = src_path.stat().st_size
    max_size = MAX_UPLOAD_SIZE_BYTES
    if file_size > max_size:
        raise ValueError("File exceeds maximum allowed size of 100 MB.")
    if file_size == 0:
        raise ValueError("Uploaded file is empty.")

    # Enforce 500 MB application storage cap (R4)
    reserved, res_id = GLOBAL_STORAGE_MANAGER.reserve(file_size)
    if not reserved:
        raise ValueError("Storage quota exceeded (500 MB limit). Automatic cleanup could not free sufficient space.")

    dest_path: Optional[Path] = None
    try:
        GLOBAL_STORAGE_MANAGER.mark_active(src_path)

        suffix = src_path.suffix.lower()
        allowed = ALLOWED_VIDEO_EXTENSIONS if video else ALLOWED_IMAGE_EXTENSIONS
        if suffix not in allowed or suffix not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported file type '{suffix}'. Use: {', '.join(sorted(allowed))}")

        # Verify magic bytes on source file
        with src_path.open("rb") as f:
            header = f.read(32)
        if not verify_magic_bytes(header, suffix):
            raise ValueError(f"Magic bytes verification failed for '{suffix}'. File is invalid or spoofed.")

        # Validate image or video dimensions and decodability on source file
        if video:
            validate_video_file(src_path)
        else:
            validate_image_file(src_path)

        # Safely copy into UPLOAD_DIR with randomized UUID name (Issue #1: Never move or delete user's source file)
        dest_path, filename = safe_copy_to_upload_dir(
            src_path,
            max_size_bytes=max_size,
            cancellation_check=cancel_fn,
        )
        GLOBAL_STORAGE_MANAGER.mark_active(dest_path)
        GLOBAL_STORAGE_MANAGER.hold(dest_path)

        if cancel_fn():
            raise OperationCancelledError(f"Request {req_id} was cancelled before inference.")

        green_budget = max(40, min(600, whole_seconds(data.get("green_budget", DEFAULT_GREEN_BUDGET), "green_budget")))
        yellow_seconds = max(1, min(10, whole_seconds(data.get("yellow_seconds", DEFAULT_YELLOW_SECONDS), "yellow_seconds")))
        all_red_seconds = max(0, min(10, whole_seconds(data.get("all_red_seconds", DEFAULT_ALL_RED_SECONDS), "all_red_seconds")))
        raw_name = data.get("junction_name") or dest_path.stem.replace("_", " ").title()
        junction_name = sanitize_junction_name(raw_name)

        result = None

        if cancel_fn():
            raise OperationCancelledError(f"Request {req_id} was cancelled.")

        if result is None:
            if video:
                result = analyse_video(dest_path, UPLOAD_DIR, cancellation_check=cancel_fn)
            else:
                result = analyse_image(dest_path, UPLOAD_DIR, cancellation_check=cancel_fn)
            result["analysis_provider"] = "local-yolo"

        if cancel_fn():
            raise OperationCancelledError(f"Request {req_id} was cancelled.")

        report = create_signal_plan(
            result["counts"],
            junction_name=junction_name,
            source="video" if video else "image",
            original_url=f"/uploads/{filename}",
            annotated_url=f"/uploads/{result['annotated_filename']}",
            detection_count=result["total_count"],
            detections=result["detections"],
            analysis_note=result.get("analysis_note"),
            analysis_provider=result.get("analysis_provider"),
            green_budget=green_budget,
            yellow_seconds=yellow_seconds,
            all_red_seconds=all_red_seconds,
        )
        cleanup_storage(UPLOAD_DIR, REPORT_DIR)
        return _save_report(report)
    except Exception:
        # Clean up only application-owned working copy in UPLOAD_DIR on failure/cancellation
        if dest_path and dest_path.is_file():
            GLOBAL_STORAGE_MANAGER.unmark_active(dest_path)
            dest_path.unlink(missing_ok=True)
        # CRITICAL: Never delete or unlink src_path under any circumstances
        raise
    finally:
        GLOBAL_STORAGE_MANAGER.unmark_active(src_path)
        if dest_path:
            GLOBAL_STORAGE_MANAGER.unmark_active(dest_path)
        GLOBAL_STORAGE_MANAGER.release(res_id)


def whole_or_part(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("sample_fps must be a number.")
    return float(value)


def _analyse_multi_video(data: dict, req_id: Optional[str], cancel_fn: Callable[[], bool]) -> dict:
    videos = data.get("videos") or {}
    if not isinstance(videos, dict) or not any(videos.values()):
        raise ValueError("At least one directional video must be provided for multi-video analysis.")

    total_size = 0
    src_paths: dict[str, Path] = {}
    dest_paths: dict[str, Path] = {}
    created_dest_files: list[Path] = []

    for dir_name, fpath_str in videos.items():
        if not fpath_str:
            continue
        norm_dir = dir_name.capitalize()
        if norm_dir not in DIRECTIONS:
            raise ValueError(f"Invalid direction: {dir_name}. Must be North, South, East, or West.")
        if norm_dir in src_paths:
            raise ValueError(f"Two videos were given for {norm_dir}.")
        src = validate_source_path(fpath_str)
        size = src.stat().st_size
        if size > MAX_VIDEO_UPLOAD_SIZE_BYTES:
            raise ValueError(f"Video for {norm_dir} exceeds maximum allowed size of 150 MB.")
        if size == 0:
            raise ValueError(f"Video for {norm_dir} is empty.")
        suffix = src.suffix.lower()
        if suffix not in ALLOWED_VIDEO_EXTENSIONS:
            raise ValueError(
                f"Unsupported file type '{suffix}' for {norm_dir}. Allowed: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}"
            )

        with src.open("rb") as f:
            header = f.read(32)
        if not verify_magic_bytes(header, suffix):
            raise ValueError(f"Magic bytes verification failed for {norm_dir} video ({suffix}).")
        validate_video_file(src)

        src_paths[norm_dir] = src
        total_size += size

    reserved, res_id = GLOBAL_STORAGE_MANAGER.reserve(total_size)
    if not reserved:
        raise ValueError("Storage quota exceeded (500 MB limit). Automatic cleanup could not free sufficient space.")

    try:
        # Safely copy each directional video into UPLOAD_DIR
        for norm_dir, src in src_paths.items():
            dest, filename = safe_copy_to_upload_dir(
                src,
                max_size_bytes=MAX_VIDEO_UPLOAD_SIZE_BYTES,
                cancellation_check=cancel_fn,
            )
            created_dest_files.append(dest)
            dest_paths[norm_dir] = dest
            GLOBAL_STORAGE_MANAGER.mark_active(dest)
            GLOBAL_STORAGE_MANAGER.hold(dest)

        if cancel_fn():
            raise OperationCancelledError(f"Request {req_id} was cancelled before inference.")

        green_budget = max(40, min(600, whole_seconds(data.get("green_budget", DEFAULT_GREEN_BUDGET), "green_budget")))
        yellow_seconds = max(1, min(10, whole_seconds(data.get("yellow_seconds", DEFAULT_YELLOW_SECONDS), "yellow_seconds")))
        all_red_seconds = max(0, min(10, whole_seconds(data.get("all_red_seconds", DEFAULT_ALL_RED_SECONDS), "all_red_seconds")))
        raw_name = data.get("junction_name") or "Multi-Camera Junction"
        junction_name = sanitize_junction_name(raw_name)
        sample_fps = max(0.5, min(10.0, whole_or_part(data.get("sample_fps", 2.0))))

        result = analyse_multi_directional_videos(
            dest_paths,
            UPLOAD_DIR,
            cancellation_check=cancel_fn,
            sample_fps=sample_fps,
        )

        if cancel_fn():
            raise OperationCancelledError(f"Request {req_id} was cancelled.")

        report = create_signal_plan(
            result["counts"],
            junction_name=junction_name,
            source="multi_video",
            original_url=None,
            annotated_url=f"/uploads/{result['annotated_filename']}",
            detection_count=result["total_count"],
            detections=result["detections"],
            analysis_note=result.get("analysis_note"),
            analysis_provider=result.get("analysis_provider"),
            green_budget=green_budget,
            yellow_seconds=yellow_seconds,
            all_red_seconds=all_red_seconds,
        )
        report["directional_metrics"] = result.get("directional_metrics", {})
        report["annotated_files"] = result.get("annotated_files", {})
        report["original_files"] = {d: f"/uploads/{p.name}" for d, p in dest_paths.items() if p}
        cleanup_storage(UPLOAD_DIR, REPORT_DIR)
        return _save_report(report)
    except Exception:
        # Clean up only application-owned copies in UPLOAD_DIR on failure/cancellation
        for dest in created_dest_files:
            if dest and dest.is_file():
                GLOBAL_STORAGE_MANAGER.unmark_active(dest)
                dest.unlink(missing_ok=True)
        # CRITICAL: Never delete or unlink any src in src_paths under any circumstances
        raise
    finally:
        for dest in created_dest_files:
            GLOBAL_STORAGE_MANAGER.unmark_active(dest)
        GLOBAL_STORAGE_MANAGER.release(res_id)


def handle_get_report(data: dict) -> dict:
    report_id = str(data.get("report_id", ""))
    if not report_id.isalnum():
        raise ValueError("Invalid report ID.")
    report_path = REPORT_DIR / f"{report_id}.json"
    if not report_path.is_file():
        raise FileNotFoundError("Report not found.")
    return open_report(report_path)


_REPORT_LOCKS: dict[str, threading.Lock] = {}
_REPORT_LOCKS_MUTEX = threading.Lock()
_REPORT_LOCKS_REFCOUNT: dict[str, int] = collections.defaultdict(int)


@contextlib.contextmanager
def acquire_report_lock(report_id: str):
    with _REPORT_LOCKS_MUTEX:
        _REPORT_LOCKS_REFCOUNT[report_id] += 1
        lock = _REPORT_LOCKS.get(report_id)
        if lock is None:
            lock = threading.Lock()
            _REPORT_LOCKS[report_id] = lock
    try:
        with lock:
            yield
    finally:
        with _REPORT_LOCKS_MUTEX:
            _REPORT_LOCKS_REFCOUNT[report_id] -= 1
            if _REPORT_LOCKS_REFCOUNT[report_id] <= 0:
                _REPORT_LOCKS.pop(report_id, None)
                _REPORT_LOCKS_REFCOUNT.pop(report_id, None)


def handle_update_cycle(data: dict) -> dict:
    report_id = str(data.get("report_id", ""))
    if not report_id.isalnum():
        raise ValueError("Invalid report ID.")
    with acquire_report_lock(report_id):
        report_path = REPORT_DIR / f"{report_id}.json"
        if not report_path.is_file():
            raise FileNotFoundError("Report not found.")

        report = open_report(report_path)
        green_budget = whole_seconds(data.get("green_budget", report.get("cycle", {}).get("estimated_full_cycle_seconds", DEFAULT_GREEN_BUDGET)), "green_budget")
        yellow_seconds = whole_seconds(data.get("yellow_seconds", report.get("cycle", {}).get("yellow_seconds_per_phase", DEFAULT_YELLOW_SECONDS)), "yellow_seconds")
        all_red_seconds = whole_seconds(data.get("all_red_seconds", report.get("cycle", {}).get("all_red_seconds_per_phase", DEFAULT_ALL_RED_SECONDS)), "all_red_seconds")

        updated_report = create_signal_plan(
            report["counts"],
            junction_name=report["junction_name"],
            source=report["source"],
            original_url=report.get("original_url"),
            annotated_url=report.get("annotated_url"),
            detection_count=report.get("model_detection_count", report.get("total_vehicle_count")),
            detections=report.get("detections"),
            analysis_note=report.get("analysis_note"),
            analysis_provider=report.get("analysis_provider"),
            green_budget=green_budget,
            yellow_seconds=yellow_seconds,
            all_red_seconds=all_red_seconds,
        )
        updated_report["report_id"] = report_id
        updated_report["analysed_at"] = report["analysed_at"]
        for field in ("directional_metrics", "annotated_files", "original_files"):
            if field in report:
                updated_report[field] = report[field]
        return _save_report(updated_report)


def handle_update_counts(data: dict) -> dict:
    report_id = str(data.get("report_id", ""))
    if not report_id.isalnum():
        raise ValueError("Invalid report ID.")
    with acquire_report_lock(report_id):
        report_path = REPORT_DIR / f"{report_id}.json"
        if not report_path.is_file():
            raise FileNotFoundError("Report not found.")

        counts = _validate_counts(data.get("counts", {}))
        report = open_report(report_path)
        analysis_note = report.get("analysis_note") or ""
        review_note = "Directional counts were reviewed and corrected manually; the original detections are unchanged."
        if review_note not in analysis_note:
            analysis_note = f"{analysis_note.rstrip()} {review_note}".strip()

        green_budget = whole_seconds(data.get("green_budget", report.get("cycle", {}).get("estimated_full_cycle_seconds", DEFAULT_GREEN_BUDGET)), "green_budget")
        yellow_seconds = whole_seconds(data.get("yellow_seconds", report.get("cycle", {}).get("yellow_seconds_per_phase", DEFAULT_YELLOW_SECONDS)), "yellow_seconds")
        all_red_seconds = whole_seconds(data.get("all_red_seconds", report.get("cycle", {}).get("all_red_seconds_per_phase", DEFAULT_ALL_RED_SECONDS)), "all_red_seconds")

        updated_report = create_signal_plan(
            counts,
            junction_name=report["junction_name"],
            source=report["source"],
            original_url=report.get("original_url"),
            annotated_url=report.get("annotated_url"),
            detection_count=report.get("model_detection_count", report.get("total_vehicle_count")),
            detections=report.get("detections"),
            analysis_note=analysis_note,
            analysis_provider=report.get("analysis_provider"),
            green_budget=green_budget,
            yellow_seconds=yellow_seconds,
            all_red_seconds=all_red_seconds,
        )
        updated_report["report_id"] = report_id
        updated_report["analysed_at"] = report["analysed_at"]
        for field in ("directional_metrics", "annotated_files", "original_files"):
            if field in report:
                updated_report[field] = report[field]
        return _save_report(updated_report)


# Cooperative Request Cancellation Registry (R6 & F12)
class BoundedCancellationRegistry:
    """
    Thread-safe, time-limited, bounded cancellation registry.

    Eliminates unbounded memory growth from unconsumed cancellation IDs
    (e.g., cancelled requests that already completed, timed out, or never existed)
    while guaranteeing reliable, zero-race cooperative cancellation.

    Features:
    - Thread-safe operations protected by an RLock.
    - Timestamped cancellation entries.
    - Automatic TTL expiration for entries older than ttl_seconds (default 300s / 5 minutes).
    - Hard bounded maximum entry capacity (default 10,000 entries) with FIFO/LRU eviction.
    - Opportunistic pruning on mutation/access without requiring background threads.
    - Full Set-like interface compatibility (in, add, discard, remove, len, iter).
    """

    def __init__(
        self,
        max_entries: Optional[int] = None,
        ttl_seconds: Optional[float] = None,
        cleanup_interval_seconds: float = 10.0,
    ) -> None:
        if max_entries is None:
            max_entries = int(_number("URBAN_FLOW_MAX_CANCEL_ENTRIES", 10000, 1, 1_000_000))
        if ttl_seconds is None:
            ttl_seconds = _number("URBAN_FLOW_CANCEL_TTL_SECONDS", 300.0, 0.001, 86400.0)

        self.max_entries = max(1, max_entries)
        self.ttl_seconds = max(0.001, float(ttl_seconds))
        self.cleanup_interval_seconds = max(0.001, float(cleanup_interval_seconds))

        self._lock = threading.RLock()
        self._entries: collections.OrderedDict[str, float] = collections.OrderedDict()
        self._active_requests: set[str] = set()
        self._last_cleanup: float = time.monotonic()

    def mark_active(self, req_id: str, now: Optional[float] = None) -> None:
        """Mark a request ID as currently queued or actively executing."""
        if req_id and isinstance(req_id, str):
            with self._lock:
                current_time = now if now is not None else time.monotonic()
                if req_id in self._entries and req_id not in self._active_requests:
                    if current_time - self._entries[req_id] > self.ttl_seconds:
                        del self._entries[req_id]
                self._active_requests.add(req_id)

    def unmark_active(self, req_id: str) -> None:
        """Unmark a request ID once execution completes or leaves the queue."""
        if req_id and isinstance(req_id, str):
            with self._lock:
                self._active_requests.discard(req_id)

    def is_active(self, req_id: str) -> bool:
        if not req_id or not isinstance(req_id, str):
            return False
        with self._lock:
            return req_id in self._active_requests

    def _cleanup_unlocked(self, now: Optional[float] = None) -> int:
        """
        Purge expired entries. Must be called while holding self._lock.
        Returns count of purged entries. Active/queued requests are preserved.
        """
        current_time = now if now is not None else time.monotonic()
        cutoff = current_time - self.ttl_seconds
        purged = 0

        expired_keys = [
            k for k, ts in self._entries.items()
            if ts <= cutoff and k not in self._active_requests
        ]
        for k in expired_keys:
            del self._entries[k]
            purged += 1

        self._last_cleanup = current_time
        return purged

    def add(self, cancel_id: str, timestamp: Optional[float] = None) -> bool:
        """
        Register a cancellation request.
        Updates timestamp if already present (moving to end of LRU/FIFO).
        Prunes expired entries and enforces max capacity.
        """
        if not cancel_id or not isinstance(cancel_id, str):
            return False

        with self._lock:
            now = timestamp if timestamp is not None else time.monotonic()

            # Opportunistic cleanup if interval elapsed or capacity reached
            if (now - self._last_cleanup >= self.cleanup_interval_seconds) or (len(self._entries) >= self.max_entries):
                self._cleanup_unlocked(now)

            if cancel_id in self._entries:
                self._entries[cancel_id] = now
                self._entries.move_to_end(cancel_id)
                return True

            # If still at max capacity after cleanup, evict oldest non-active orphan entry
            while len(self._entries) >= self.max_entries:
                orphan_key = next((k for k in self._entries if k not in self._active_requests), None)
                if orphan_key is not None:
                    del self._entries[orphan_key]
                else:
                    # All current entries are for active requests.
                    # Keep active cancellations outside the orphan limit, but reject excess orphans.
                    if cancel_id not in self._active_requests:
                        return False
                    break

            self._entries[cancel_id] = now
            return True

    def cancel(self, cancel_id: str, timestamp: Optional[float] = None) -> bool:
        """Alias for add."""
        return self.add(cancel_id, timestamp=timestamp)

    def is_cancelled(self, req_id: Optional[str], now: Optional[float] = None) -> bool:
        """
        Check if a request is registered as cancelled and not expired.
        Thread-safe and non-consuming. Preserves active/queued requests.
        """
        if not req_id or not isinstance(req_id, str):
            return False

        with self._lock:
            if req_id not in self._entries:
                return False

            current_time = now if now is not None else time.monotonic()
            ts = self._entries[req_id]
            if req_id in self._active_requests:
                return True

            if current_time - ts > self.ttl_seconds:
                # Expired orphan
                del self._entries[req_id]
                return False

            return True

    def pop(self, req_id: Optional[str] = None, now: Optional[float] = None) -> bool:
        """
        Consume and remove cancellation for req_id.
        Returns True if req_id was registered and not expired (or actively queued).
        Returns False if req_id is None, invalid, or expired.
        """
        if req_id is None or not isinstance(req_id, str):
            return False

        with self._lock:
            if req_id not in self._entries:
                return False

            current_time = now if now is not None else time.monotonic()
            ts = self._entries.pop(req_id)
            if req_id in self._active_requests:
                return True

            if current_time - ts > self.ttl_seconds:
                return False

            return True

    def discard(self, req_id: str) -> bool:
        """Set-like discard: removes req_id if present without error."""
        if not req_id or not isinstance(req_id, str):
            return False
        with self._lock:
            if req_id in self._entries:
                del self._entries[req_id]
                return True
            return False

    def remove(self, req_id: str) -> None:
        """Set-like remove: removes req_id or raises KeyError."""
        if not self.discard(req_id):
            raise KeyError(req_id)

    def cleanup(self, now: Optional[float] = None) -> int:
        """Explicitly purge expired entries."""
        with self._lock:
            return self._cleanup_unlocked(now)

    def clear(self) -> None:
        """Clear all registered cancellations."""
        with self._lock:
            self._entries.clear()
            self._last_cleanup = time.monotonic()

    def get_stats(self) -> dict:
        """Diagnostic stats."""
        with self._lock:
            return {
                "size": len(self._entries),
                "max_entries": self.max_entries,
                "ttl_seconds": self.ttl_seconds,
            }

    def __contains__(self, req_id: object) -> bool:
        if isinstance(req_id, str):
            return self.is_cancelled(req_id)
        return False

    def __len__(self) -> int:
        with self._lock:
            self._cleanup_unlocked()
            return len(self._entries)

    def __iter__(self):
        with self._lock:
            self._cleanup_unlocked()
            return iter(list(self._entries.keys()))

    def __repr__(self) -> str:
        with self._lock:
            return f"<BoundedCancellationRegistry size={len(self._entries)}/{self.max_entries} ttl={self.ttl_seconds}s>"


CANCELLED_REQUESTS = BoundedCancellationRegistry()
_cancel_lock = CANCELLED_REQUESTS._lock


def cancel_request(cancel_id: str) -> bool:
    """Register request cancellation in a thread-safe manner."""
    if cancel_id:
        success = CANCELLED_REQUESTS.add(cancel_id)
        if success:
            LOGGER.info("Registered cancellation for request ID: %s", cancel_id)
        else:
            LOGGER.warning("Cancellation rejected for request ID (capacity exceeded): %s", cancel_id)
        return success
    return False


def is_request_cancelled(req_id: Optional[str]) -> bool:
    return CANCELLED_REQUESTS.is_cancelled(req_id)


def pop_cancelled_request(req_id: Optional[str]) -> bool:
    if not req_id or not isinstance(req_id, str):
        return False
    return CANCELLED_REQUESTS.pop(req_id)


def handle_directions(data: dict) -> dict:
    """Return available junction directions (read scope)."""
    return {"directions": list(DIRECTIONS)}


def handle_cancel(data: dict) -> dict:
    """Handle task cancellation request from Electron (R6)."""
    cancel_id = str(data.get("cancel_id", "")).strip()
    if not cancel_id:
        return {"cancelled": False, "error": "Missing cancel_id"}
    success = cancel_request(cancel_id)
    if not success:
        return {"cancelled": False, "error": "Cancellation rejected: registry capacity exceeded"}
    return {"cancelled": cancel_id}


# --- VIT campus simulation and camera areas, like /api/vit and /api/camera-zones in the web version ---
def _checked(model: type[BaseModel], data: dict):
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ValueError("Invalid request: the values are not valid.") from exc


def _camera_picture(data: dict):
    with validate_source_path(data.get("file_path")).open("rb") as file:
        try:
            return read_picture(file)
        except PictureError as exc:
            raise ValueError(f"Invalid request: {exc}") from exc


def handle_vit_control(data: dict) -> dict:
    """Decide the lights of the VIT campus simulation."""
    network = _checked(VitControlInput, data)
    cameras = CAMERA_MONITOR.snapshot(network.session)
    return {"commands": control_network([junction.model_dump() for junction in network.junctions], cameras), "cameras": cameras}


def handle_camera_check(data: dict) -> dict:
    """Judge the newest picture of one camera. No picture at all means the camera is offline."""
    check = _checked(CameraCheckInput, data)
    result = assess_frame(_camera_picture(data)) if data.get("file_path") else {"status": "offline"}
    return {**result, **CAMERA_MONITOR.record(check.session, check.camera, result["status"], check.frame_time)}


def handle_camera_count(data: dict) -> dict:
    """Count the vehicles inside the counting area of one camera picture."""
    try:
        area = parse_zone(data.get("zone"))
    except PictureError as exc:  # the app window answers with "bad request", as the web version does
        raise ValueError(f"Invalid request: {exc}") from exc
    frame = _camera_picture(data)
    return {**assess_frame(frame), **count_in_zone(frame, area, LIMITS.image_timeout)}


def handle_camera_zones(_data: dict) -> dict:
    return {"zones": {d: load_camera_geometry(d).approach_zone for d in DIRECTIONS}}


def handle_save_camera_zone(data: dict) -> dict:
    """Save the counting area of one approach camera. Video analysis then counts only inside it."""
    if data.get("direction") not in DIRECTIONS:
        raise ValueError("Unknown direction.")
    points = _checked(CameraZoneInput, {"points": data.get("points")}).points
    try:
        save_approach_zone(data["direction"], points)
    except (OSError, ValueError) as exc:
        LOGGER.error("Could not save the counting area: %s", exc)
        raise ValueError("The counting area could not be saved.") from exc
    return handle_camera_zones({})


# --- IPC Worker Authentication & Action Scoping (U-02) ---
ACTION_REQUIRED_SCOPES = {
    "health": "read",
    "copyright": "read",
    "directions": "read",
    "get-report": "read",
    "simulate": "reports:write",
    "calculate-signal-plan": "reports:write",
    "signal-plan": "reports:write",
    "update-cycle": "reports:write",
    "update-counts": "reports:write",
    "analyse-image": "inference:write",
    "analyse-video": "inference:write",
    "analyse-multi-video": "inference:write",
    "vit-control": "inference:write",
    "camera-check": "inference:write",
    "camera-count": "inference:write",
    "camera-zones": "read",
    "save-camera-zone": "reports:write",
    "cancel": "admin",
}


def _safe_equals(a: str, b: str) -> bool:
    """Constant-time comparison that tolerates non-ASCII input (compare bytes)."""
    return hmac.compare_digest(a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass"))


def get_expected_ipc_tokens() -> list[str]:
    """Retrieve expected session / API tokens from environment or security config."""
    tokens = []
    env_token = os.environ.get("URBAN_FLOW_IPC_TOKEN", "").strip()
    if is_strong_token(env_token):
        tokens.append(env_token)
    try:
        from security_config import get_or_create_api_token
        master = get_or_create_api_token().strip()
        if master and master not in tokens:
            tokens.append(master)
    except Exception:
        pass
    return tokens


def verify_ipc_auth(req: dict) -> tuple[bool, str]:
    """
    Validate caller token using constant-time comparison and check required action scope (U-02, V-02).
    Returns (is_authorized, error_message).
    """
    action = req.get("action")
    required_scope = ACTION_REQUIRED_SCOPES.get(action)
    if not required_scope:
        return False, f"Unknown action: {action}"

    # Only the desktop app itself sets this field. "data" can contain values from its page.
    token = req.get("token")

    if not token or not isinstance(token, str):
        return False, "Unauthorized: invalid IPC token or insufficient scope"

    token_str = token.strip()
    expected_tokens = get_expected_ipc_tokens()
    is_valid_token = False

    for exp in expected_tokens:
        if exp and _safe_equals(token_str, exp):
            is_valid_token = True
            break

    # Also check against derived scoped tokens from security_config
    if not is_valid_token:
        try:
            from security_config import get_token_scopes
            scopes = get_token_scopes(token_str)
            if scopes and (required_scope in scopes or "admin" in scopes):
                is_valid_token = True
        except Exception:
            pass

    if not is_valid_token:
        return False, "Unauthorized: invalid IPC token or insufficient scope"

    # Verify scope attached to the request
    caller_scope = req.get("scope")
    if not caller_scope and isinstance(req.get("data"), dict):
        caller_scope = req["data"].get("scope")

    if caller_scope:
        if caller_scope != required_scope and caller_scope != "admin":
            return False, "Unauthorized: invalid IPC token or insufficient scope"

    return True, ""


HANDLERS = {
    "health": handle_health,
    "copyright": handle_copyright,
    "directions": handle_directions,
    "simulate": handle_simulate,
    "calculate-signal-plan": handle_calculate_signal_plan,
    "signal-plan": handle_calculate_signal_plan,
    "analyse-image": lambda d, req_id=None: handle_analyse(d, video=False, req_id=req_id),
    "analyse-video": lambda d, req_id=None: handle_analyse(d, video=True, req_id=req_id),
    "analyse-multi-video": lambda d, req_id=None: handle_analyse_multi_video(d, req_id=req_id),
    "get-report": handle_get_report,
    "update-cycle": handle_update_cycle,
    "update-counts": handle_update_counts,
    "vit-control": handle_vit_control,
    "camera-check": handle_camera_check,
    "camera-count": handle_camera_count,
    "camera-zones": handle_camera_zones,
    "save-camera-zone": handle_save_camera_zone,
    "cancel": handle_cancel,
}


def process_ipc_request(req: dict) -> dict:
    """
    Authenticate, validate action scope, and process a single IPC request (U-02).
    """
    req_id = req.get("id")
    action = req.get("action")
    data = req.get("data") or {}

    if req_id and isinstance(req_id, str):
        CANCELLED_REQUESTS.mark_active(req_id)

    try:
        authorized, auth_err = verify_ipc_auth(req)
        if not authorized:
            LOGGER.warning("IPC request rejected: action=%s, reason=%s", action, auth_err)
            return {"id": req_id, "ok": False, "error": auth_err, "detail": auth_err}

        if pop_cancelled_request(req_id):
            LOGGER.info("Skipping execution of pre-cancelled request: %s", req_id)
            return {"id": req_id, "ok": True, "result": {"cancelled": True}}

        handler = HANDLERS.get(action)
        if not handler:
            unknown_err = f"Unknown action: {action}"
            return {"id": req_id, "ok": False, "error": unknown_err, "detail": unknown_err}

        try:
            if action in ANALYSES:
                result = handler(data, req_id=req_id)
            else:
                result = handler(data)

            if pop_cancelled_request(req_id):
                if action in {"update-counts", "update-cycle"}:
                    LOGGER.info("Write action %s already committed before cancellation check: %s", action, req_id)
                    return {"id": req_id, "ok": True, "result": result}
                LOGGER.info("Discarding result of cancelled request: %s", req_id)
                if action in ANALYSES and isinstance(result, dict) and str(result.get("report_id", "")).isalnum():
                    # Stopped after its report was saved: nobody will ever ask for it (UF-24)
                    (REPORT_DIR / f"{result['report_id']}.json").unlink(missing_ok=True)
                return {"id": req_id, "ok": True, "result": {"cancelled": True}}

            return {"id": req_id, "ok": True, "result": result}
        except Exception as e:
            is_cancelled = False
            if req_id and is_request_cancelled(req_id):
                is_cancelled = True
            elif isinstance(e, OperationCancelledError):
                is_cancelled = True

            if is_cancelled:
                pop_cancelled_request(req_id)
                LOGGER.info("Operation for request %s was cancelled.", req_id)
                return {"id": req_id, "ok": True, "result": {"cancelled": True}}

            LOGGER.exception("Error processing request: %s", e)
            if isinstance(e, (ValueError, FileNotFoundError, PermissionError)) or type(e).__name__ in {"ModelUnavailableError"}:
                err_msg = str(e)
                err_msg = os.path.basename(err_msg) if ("\\" in err_msg or "/" in err_msg) else err_msg
            else:
                # Unexpected internal errors: details stay in the log, not the response
                err_msg = "Internal error while processing the request."
            return {"id": req_id, "ok": False, "error": err_msg, "detail": err_msg}
    finally:
        if req_id and isinstance(req_id, str):
            CANCELLED_REQUESTS.unmark_active(req_id)


_hanging: list[concurrent.futures.Future] = []


def run_analysis(req: dict) -> dict:
    """
    process_ipc_request in a thread of its own. If it does not end long after it was stopped, it hangs inside a
    library (UF-13): then this answers for it, so that the next analysis can run.
    """
    def refuse(text: str) -> dict:
        return {"id": req.get("id"), "ok": False, "error": text, "detail": text}

    _hanging[:] = [future for future in _hanging if not future.done()]
    if len(_hanging) >= LIMITS.max_jobs:
        CANCELLED_REQUESTS.unmark_active(req.get("id"))
        return refuse("The analysis is unavailable because it hangs. Please restart Urban Flow.")
    deadline = time.monotonic() + LIMITS.timeout_for(ANALYSES[req["action"]])
    stopped_at = None
    work = start_worker(process_ipc_request, req, name="Analysis")
    while not concurrent.futures.wait([work], timeout=0.5).done:
        now = time.monotonic()
        if stopped_at is None and (now > deadline or APP_GONE.is_set() or is_request_cancelled(req.get("id"))):
            stopped_at = now
        if stopped_at is not None and now - stopped_at >= GIVE_UP_SECONDS:
            LOGGER.error("Analysis %s hangs %g seconds after it was stopped. It is given up.", req.get("id"), GIVE_UP_SECONDS)
            _hanging.append(work)
            if not APP_GONE.is_set():
                try:
                    recover_model(GIVE_UP_SECONDS / 2)
                except Exception:
                    LOGGER.exception("The detection model could not be loaded again")
            return refuse("The analysis timed out. Try another video.")
    if isinstance(work.exception(), BaseException):  # for example SystemExit, which must not end this program
        LOGGER.error("Analysis %s crashed", req.get("id"), exc_info=work.exception())
        return refuse("Internal error while processing the request.")
    return work.result()


def main():
    global APPROVED_SOURCE_DIRS
    APPROVED_SOURCE_DIRS = (UPLOAD_DIR,)

    # Centralized PyTorch thread configuration at startup to prevent oversubscription (Issue #5)
    try:
        configure_pytorch_threads()
    except Exception as exc:
        LOGGER.warning("Could not initialize centralized PyTorch thread settings: %s", exc)

    # Signal readiness to Electron
    print(json.dumps({"event": "ready", "app": "urban_flow"}), flush=True)
    warmup_model(async_mode=True)
    # Remove what an interrupted run has left (UF-11)
    threading.Thread(target=cleanup_storage, args=(UPLOAD_DIR, REPORT_DIR), daemon=True).start()

    stdout_lock = threading.Lock()

    def _send_response(resp: dict):
        line = json.dumps(resp) + "\n"
        with stdout_lock:
            sys.stdout.write(line)
            sys.stdout.flush()

    FAST_ACTIONS = {
        "health",
        "copyright",
        "directions",
        "get-report",
        "list-reports",
        "simulate",
        "calculate-signal-plan",
        "signal-plan",
        "update-cycle",
        "update-counts",
        "vit-control",
        "camera-check",
        "camera-count",
        "camera-zones",
        "save-camera-zone",
    }
    fast_executor = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="FastIpcWorker")
    # One analysis runs, a few wait. The None that ends the loop needs no place of its own: it can wait for one.
    request_queue: queue.Queue[Optional[dict]] = queue.Queue(maxsize=max(1, LIMITS.max_queued))

    def _reader():
        try:
            for line in sys.stdin:
                line = line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                    action = req.get("action")
                    if action == "cancel":
                        # W-02: Validate session credentials before executing cancellation in reader thread
                        is_auth, err_msg = verify_ipc_auth(req)
                        if not is_auth:
                            if req.get("id"):
                                auth_fail_msg = err_msg or "Unauthorized: invalid IPC token or insufficient scope"
                                _send_response({"id": req.get("id"), "ok": False, "error": auth_fail_msg, "detail": auth_fail_msg})
                            continue
                        cancel_res = handle_cancel(req.get("data") or {})
                        if req.get("id"):
                            if cancel_res.get("cancelled") is not False:
                                _send_response({"id": req.get("id"), "ok": True, "result": {"cancelled": True}})
                            else:
                                err = cancel_res.get("error", "Cancellation rejected")
                                _send_response({"id": req.get("id"), "ok": False, "error": err, "detail": err})
                        continue
                    if action in FAST_ACTIONS:
                        req_id = req.get("id")
                        if req_id:
                            CANCELLED_REQUESTS.mark_active(req_id)
                        try:
                            fast_executor.submit(lambda r=req: _send_response(process_ipc_request(r)))
                        except Exception:
                            if req_id:
                                CANCELLED_REQUESTS.unmark_active(req_id)
                            raise
                        continue
                    if req.get("id"):
                        CANCELLED_REQUESTS.mark_active(req["id"])
                    try:
                        request_queue.put_nowait(req)
                    except queue.Full:
                        CANCELLED_REQUESTS.unmark_active(req.get("id"))
                        busy = "Too many requests: other videos are being analysed. Please retry in a few moments."
                        _send_response({"id": req.get("id"), "ok": False, "error": busy, "detail": busy})
                except Exception as ex:
                    LOGGER.error("Failed to parse stdin line: %s", ex)
        finally:
            APP_GONE.set()  # the desktop app was closed or has crashed: stop the analysis, start no other one
            request_queue.put(None)

    reader_thread = threading.Thread(target=_reader, daemon=True)
    reader_thread.start()

    while True:
        req = request_queue.get()
        if req is None:
            break
        resp = run_analysis(req) if req.get("action") in ANALYSES else process_ipc_request(req)
        try:
            _send_response(resp)
        except OSError:
            if not APP_GONE.is_set():
                raise
            break  # the app is gone, nobody reads the answer

    try:
        fast_executor.shutdown(wait=False)
    except Exception:
        pass


if __name__ == "__main__":
    main()
