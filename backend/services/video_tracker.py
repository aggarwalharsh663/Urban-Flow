# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
UrbanFlow - Multi-Directional Video Tracking & Temporal Analysis Engine.
Provides deterministic, lightweight IoU + Centroid multi-object tracking,
video safety bounds verification, and directional traffic demand estimation.
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
try:
    import torch
except (ImportError, OSError):
    torch = None

try:
    from services.stop_line import box_contact_point, draw_counting_zone, on_other_side, point_in_zone, resolve_counting_zone, side_divider
except ImportError:  # pragma: no cover - package-relative import when run from repo root
    from backend.services.stop_line import box_contact_point, draw_counting_zone, on_other_side, point_in_zone, resolve_counting_zone, side_divider

try:
    from scipy.optimize import linear_sum_assignment as _scipy_lsa  # optional
except Exception:  # scipy is not bundled with the desktop runtime
    _scipy_lsa = None

try:
    from security_config import (
        MAX_VEHICLE_COUNT,
        MAX_VIDEO_DURATION_SECONDS,
        MAX_VIDEO_FRAMES,
        MAX_VIDEO_HEIGHT,
        MAX_VIDEO_WIDTH,
        OperationCancelledError,
        verify_magic_bytes,
    )
    from services.detection import (
        DETECTION_CLASS_IDS,
        DIRECTION_COLORS_BGR,
        VEHICLE_CLASSES,
        _available_model_path,
        _get_model,
        _is_duplicate_or_enclosed,
        configure_pytorch_threads,
        get_inference_lock,
        get_pytorch_thread_config,
        set_inference_priority,
    )
    from services import detection as _detection
except ImportError:
    from backend.security_config import (
        MAX_VEHICLE_COUNT,
        MAX_VIDEO_DURATION_SECONDS,
        MAX_VIDEO_FRAMES,
        MAX_VIDEO_HEIGHT,
        MAX_VIDEO_WIDTH,
        OperationCancelledError,
        verify_magic_bytes,
    )
    from backend.services.detection import (
        DETECTION_CLASS_IDS,
        DIRECTION_COLORS_BGR,
        VEHICLE_CLASSES,
        _available_model_path,
        _get_model,
        _is_duplicate_or_enclosed,
        configure_pytorch_threads,
        get_inference_lock,
        get_pytorch_thread_config,
        set_inference_priority,
    )
    from backend.services import detection as _detection

LOGGER = logging.getLogger("video_tracker")

# Video Analysis Configuration & Memory Bounds
DEFAULT_SAMPLE_FPS = 2.0  # Default sampling rate for directional clips (UI also sends 2.0)
MIN_VIDEO_DURATION_SECONDS = 2.0
MAX_VIDEO_DURATION_CAP = 120.0  # Support up to 120 seconds per direction
MAX_DECODED_PIXELS = 8_294_400  # 4K UHD (3840x2160)
MAX_FRAME_WIDTH = 3840
MAX_FRAME_HEIGHT = 2160
MAX_INFERENCE_DIMENSION = 1280  # Bounded resolution for YOLO inference (preserves HD details & aspect ratio)
MAX_INFERENCE_BATCH_SIZE = 8  # Bounded batch size for streaming YOLO inference
MAX_SAMPLED_FRAMES_PER_CLIP = 180  # Upper bound on sampled frames per clip to prevent unbounded memory
MAX_TRACKER_TRACKS = 500
MAX_DISAPPEARED_FRAMES = 3  # Minimum missed samples before a track is retired
MAX_DISAPPEARED_SECONDS = 2.5  # Keep tracks alive through ~2.5 s occlusions regardless of sampling rate
REID_WINDOW_SECONDS = 4.0  # Retired tracks can be revived (same vehicle re-emerging) within this window
REFERENCE_SAMPLE_INTERVAL = 0.5  # Gating distances are tuned for 0.5 s between samples and scale with dt
MAX_MATCH_COST = 0.85  # Association cost above which a track/detection pair is rejected
MIN_DISPLACEMENT_PX = 25.0  # Pixel threshold to distinguish moving vs stationary vehicles


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.getenv(name, "").strip() or default)))
    except ValueError:
        return default


def _env_float(name: str, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(os.getenv(name, "").strip() or default)))
    except ValueError:
        return default


# YOLO input size for video frames (was a fixed 640, which missed small/distant vehicles).
VIDEO_INFERENCE_IMGSZ = (_env_int("URBANFLOW_VIDEO_IMGSZ", 640, 320, 1280) // 32) * 32
# Single whole-junction video: how densely to sample and how many frames at most.
JUNCTION_VIDEO_SAMPLE_FPS = _env_float("URBANFLOW_JUNCTION_SAMPLE_FPS", 3.0, 0.5, 10.0)
JUNCTION_VIDEO_MAX_FRAMES = _env_int("URBANFLOW_JUNCTION_MAX_FRAMES", 48, 4, 180)

DIRECTIONS = ("North", "South", "East", "West")


def validate_decoded_frame(
    frame: np.ndarray,
    max_w: int = MAX_FRAME_WIDTH,
    max_h: int = MAX_FRAME_HEIGHT,
    max_pixels: int = MAX_DECODED_PIXELS,
) -> None:
    """
    Strict frame-level validation:
    - Ensures frame is a non-null NumPy array of dtype uint8
    - Verifies 3-channel BGR format
    - Asserts width and height are positive
    - Rejects frames exceeding maximum dimensions or pixel limits
    """
    if frame is None or not isinstance(frame, np.ndarray):
        raise ValueError("Corrupt or null decoded frame encountered.")
    if frame.dtype != np.uint8:
        raise ValueError(f"Invalid frame dtype '{frame.dtype}': expected uint8.")
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError(f"Invalid frame shape {frame.shape}: expected 3-channel BGR.")
    h, w = frame.shape[:2]
    if h <= 0 or w <= 0:
        raise ValueError(f"Invalid decoded frame dimensions ({w}x{h}).")
    if w > max_w or h > max_h or (w * h) > max_pixels:
        raise ValueError(
            f"Decoded frame dimensions ({w}x{h}, {w * h:,} pixels) exceed safety limit "
            f"(max {max_w}x{max_h}, {max_pixels:,} pixels)."
        )


def compute_inference_dimensions(
    orig_w: int,
    orig_h: int,
    max_dim: int = MAX_INFERENCE_DIMENSION,
) -> tuple[int, int, float, float]:
    """
    Calculates bounded inference dimensions preserving aspect ratio.
    Returns: (target_w, target_h, scale_x, scale_y)
    where scale_x = orig_w / target_w, scale_y = orig_h / target_h.
    """
    if orig_w <= 0 or orig_h <= 0:
        raise ValueError(f"Invalid dimensions for scaling: ({orig_w}x{orig_h}).")

    max_side = max(orig_w, orig_h)
    if max_side <= max_dim:
        return orig_w, orig_h, 1.0, 1.0

    scale = max_dim / float(max_side)
    target_w = max(16, int(round(orig_w * scale)))
    target_h = max(16, int(round(orig_h * scale)))
    scale_x = orig_w / float(target_w)
    scale_y = orig_h / float(target_h)
    return target_w, target_h, scale_x, scale_y


def scale_box_to_original(
    box: list[int],
    scale_x: float,
    scale_y: float,
    orig_w: Optional[int] = None,
    orig_h: Optional[int] = None,
) -> list[int]:
    """Transforms a bounding box from inference coordinate space back to original video space."""
    x1 = int(round(box[0] * scale_x))
    y1 = int(round(box[1] * scale_y))
    x2 = int(round(box[2] * scale_x))
    y2 = int(round(box[3] * scale_y))
    if orig_w is not None:
        x1 = max(0, min(orig_w, x1))
        x2 = max(0, min(orig_w, x2))
    if orig_h is not None:
        y1 = max(0, min(orig_h, y1))
        y2 = max(0, min(orig_h, y2))
    return [x1, y1, x2, y2]


def scale_box_to_inference(
    box: list[int],
    scale_x: float,
    scale_y: float,
) -> list[int]:
    """Transforms a bounding box from original video space to inference coordinate space."""
    return [
        int(round(box[0] / scale_x)),
        int(round(box[1] / scale_y)),
        int(round(box[2] / scale_x)),
        int(round(box[3] / scale_y)),
    ]


def compute_iou(box1: list[int], box2: list[int]) -> float:
    """Compute Intersection-over-Union between two [x1, y1, x2, y2] bounding boxes."""
    x1 = max(box1[0], box2[0])
    y1 = max(box1[1], box2[1])
    x2 = min(box1[2], box2[2])
    y2 = min(box1[3], box2[3])

    intersection = max(0, x2 - x1) * max(0, y2 - y1)
    if intersection == 0:
        return 0.0

    area1 = max(0, box1[2] - box1[0]) * max(0, box1[3] - box1[1])
    area2 = max(0, box2[2] - box2[0]) * max(0, box2[3] - box2[1])
    union = area1 + area2 - intersection
    return float(intersection / union) if union > 0 else 0.0


@dataclass
class CameraGeometry:
    """
    Per-camera road layout used to separate the monitored approach from opposing
    and cross traffic. Values are fractions of frame width / height.

    Defaults reproduce the original layout (approach left of a median at 60% of
    the width, stop-line horizon at 30% of the height). Override them per
    direction in backend/camera_geometry.json (or the file named by the
    URBANFLOW_CAMERA_GEOMETRY environment variable), e.g.

        {"default": {"median_x": 0.6},
         "East": {"median_x": 0.45, "horizon_y": 0.2},
         "West": {"filters_enabled": false}}

    Set "filters_enabled": false for cameras that only see the approach lanes.
    """

    median_x: float = 0.60
    median_x_top: Optional[float] = None  # divider x at the stop line, if it looks slanted
    horizon_y: float = 0.30
    edge_x: float = 0.02
    cross_traffic_y: float = 0.36
    approach_side: str = "left"  # "left" or "right" of the median
    filters_enabled: bool = True
    # Counting zone: only vehicles whose road contact point is inside it are counted.
    # approach_zone is a polygon of [x, y] fractions (the approach lanes behind the
    # zebra crossing). Without it the zebra crossing is found automatically, and
    # stop_line_y (fraction of height) is the last-resort stop line.
    approach_zone: Optional[list] = None
    auto_detect_stop_line: bool = True
    stop_line_y: float = 0.45

    def corridor(self, w: float) -> tuple[float, float]:
        if not self.filters_enabled:
            return 0.0, w
        if self.approach_side == "right":
            return self.median_x * w, (1.0 - self.edge_x) * w
        return self.edge_x * w, self.median_x * w


_GEOMETRY_FIELDS = {f for f in CameraGeometry.__dataclass_fields__}


def _geometry_config_path() -> Path:
    env_path = os.getenv("URBANFLOW_CAMERA_GEOMETRY", "").strip()
    if env_path:
        return Path(env_path)
    return Path(__file__).resolve().parents[1] / "camera_geometry.json"


def load_camera_geometry(direction: Optional[str] = None) -> CameraGeometry:
    """Load the camera geometry for one approach, falling back to defaults on any problem."""
    path = _geometry_config_path()
    values: dict = {}
    try:
        if path.is_file() and path.stat().st_size <= 64 * 1024:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in ("default", direction):
                    section = raw.get(key) if key else None
                    if isinstance(section, dict):
                        values.update({k: v for k, v in section.items() if k in _GEOMETRY_FIELDS})
    except Exception as exc:  # malformed config must never break analysis
        LOGGER.warning("Ignoring invalid camera geometry config %s: %s", path, exc)
        values = {}

    geometry = CameraGeometry()
    for key, value in values.items():
        try:
            if key in ("filters_enabled", "auto_detect_stop_line"):
                setattr(geometry, key, bool(value))
            elif key == "approach_zone":
                pts = [
                    [max(0.0, min(1.0, float(p[0]))), max(0.0, min(1.0, float(p[1])))]
                    for p in value
                ][:32]
                if len(pts) >= 3:
                    geometry.approach_zone = pts
            elif key == "approach_side":
                setattr(geometry, key, "right" if str(value).lower() == "right" else "left")
            else:
                setattr(geometry, key, max(0.0, min(1.0, float(value))))
        except (TypeError, ValueError):
            continue
    return geometry


def _hungarian(cost: list[list[float]]) -> list[int]:
    """Minimum-cost assignment for an n x m matrix with n <= m. Returns column per row."""
    n, m = len(cost), len(cost[0])
    inf = float("inf")
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    p = [0] * (m + 1)
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = inf
            j1 = 0
            row = cost[i0 - 1]
            for j in range(1, m + 1):
                if not used[j]:
                    cur = row[j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    result = [-1] * n
    for j in range(1, m + 1):
        if p[j]:
            result[p[j] - 1] = j - 1
    return result


def linear_assignment(costs: np.ndarray) -> list[tuple[int, int]]:
    """
    Globally optimal track/detection assignment (replaces the old greedy loop,
    which swapped IDs between neighbouring vehicles in dense queues).
    """
    if costs.size == 0:
        return []
    if _scipy_lsa is not None:
        rows, cols = _scipy_lsa(costs)
        return [(int(r), int(c)) for r, c in zip(rows, cols)]
    n, m = costs.shape
    if n * m > 250_000:  # pathological sizes: fall back to greedy to bound CPU time
        work = costs.copy()
        pairs = []
        for _ in range(min(n, m)):
            r, c = np.unravel_index(np.argmin(work), work.shape)
            pairs.append((int(r), int(c)))
            work[r, :] = np.inf
            work[:, c] = np.inf
        return pairs
    if n <= m:
        assign = _hungarian(costs.tolist())
        return [(r, c) for r, c in enumerate(assign) if c >= 0]
    assign = _hungarian(costs.T.tolist())
    return [(r, c) for c, r in enumerate(assign) if r >= 0]


@dataclass
class VehicleTrack:
    track_id: int
    label: str
    box: list[int]
    centroid: tuple[float, float]
    confidence: float
    first_seen_sec: float
    last_seen_sec: float
    initial_centroid: tuple[float, float]
    history: list[tuple[float, tuple[float, float]]] = field(default_factory=list)
    disappeared: int = 0
    total_displacement: float = 0.0
    is_stationary: bool = True
    is_cross_traffic: bool = False
    is_opposing: bool = False
    is_approach_target: bool = True
    hits: int = 1
    velocity: tuple[float, float] = (0.0, 0.0)  # px / second, smoothed
    direction: Optional[str] = None
    direction_votes: list[str] = field(default_factory=list)
    zone_hits: int = 0  # sightings with the road contact point inside the counting zone
    zone_conf_max: float = 0.0
    other_side_hits: int = 0  # sightings behind the stop line but across the road divider
    zone_first_y: Optional[float] = None  # road contact y at the first / latest sighting inside the zone
    zone_last_y: Optional[float] = None
    zone_deep_hits: int = 0  # zone sightings well inside the polygon (not on its border)


_DEEP_MARGIN = float(os.environ.get('URBANFLOW_ZONE_BORDER_MARGIN', '0.035'))
_RATIO0 = float(os.environ.get('URBANFLOW_TRACK_SIZE_RATIO', '2.5'))
_DISTK = float(os.environ.get('URBANFLOW_TRACK_JUMP_LENGTHS', '6'))
_ONE_SIGHTING_OK = os.environ.get('URBANFLOW_ONE_SIGHTING', '1') != '0'
_MIN_ZONE_HITS = int(os.environ.get('URBANFLOW_MIN_ZONE_HITS', '2'))        # sightings inside the zone needed to count a vehicle
_ONE_SIGHTING_CONF = float(os.environ.get('URBANFLOW_ONE_SIGHTING_CONF', '0.5'))
_ONE_SIGHTING_ANYWHERE = os.environ.get('URBANFLOW_ONE_SIGHTING_ANYWHERE', '0') != '0'  # allow a single confident sighting in the middle of the clip
_DETECT_CONF = float(os.environ.get('URBANFLOW_DETECT_CONF', '0.25'))      # detector confidence threshold for video clips
_MIN_BOX_BASE = float(os.environ.get('URBANFLOW_MIN_BOX_PX', '12'))   # smallest box (at 1280 px width) that is trusted
_MIN_BOX_FLOOR = int(os.environ.get('URBANFLOW_MIN_BOX_FLOOR', '6'))
_MIN_SAMPLE_FPS = float(os.environ.get('URBANFLOW_MIN_SAMPLE_FPS', '0'))     # look at least this often (0 = use what the caller asks for)
_EDGE_ASPECT = float(os.environ.get('URBANFLOW_EDGE_ASPECT', '4.5'))        # widest box shape trusted when the box touches the frame edge (a cut-off vehicle)
_TWO_WHEELERS = {"motorcycle", "bicycle", "motorbike", "scooter", "bike"}


def _box_area(b) -> float:
    return max(1.0, float(b[2] - b[0])) * max(1.0, float(b[3] - b[1]))


def _compatible_shapes(tr: "VehicleTrack", det_box, track_label: str, det_label: Optional[str],
                       elapsed_scale: float = 1.0) -> bool:
    """Same kind of vehicle (two-wheeler vs. four-wheeler) and a similar apparent size."""
    if det_label is not None:
        if (str(track_label).lower() in _TWO_WHEELERS) != (str(det_label).lower() in _TWO_WHEELERS):
            return False
    ratio = _box_area(det_box) / _box_area(tr.box)
    # Apparent size can only change gradually between two samples (more if samples were missed)
    limit = min(3.3, _RATIO0 + 0.5 * (max(1.0, elapsed_scale) - 1.0))
    return (1.0 / limit) <= ratio <= limit


class CentroidIoUTracker:
    """
    Lightweight, deterministic multi-object tracker combining IoU and Euclidean
    centroid proximity. Features trajectory vector filtering to isolate monitored
    approach vehicles (queueing at red lights and discharging through the junction)
    from opposing-lane traffic and perpendicular cross-traffic.

    Accuracy notes:
    - Each track keeps a smoothed velocity; association compares detections with
      the track's *predicted* position, so fast vehicles sampled at 1-2 fps keep
      their identity instead of being re-counted every sample.
    - Gating distances scale with the time since the track was last seen.
    - Assignment is globally optimal (Hungarian) instead of greedy.
    - Recently retired tracks can be revived when the same vehicle re-emerges
      from an occlusion, so it is not counted twice.
    """

    def __init__(
        self,
        max_disappeared: int = MAX_DISAPPEARED_FRAMES,
        min_displacement: float = MIN_DISPLACEMENT_PX,
        geometry: Optional[CameraGeometry] = None,
        reid_window_sec: float = REID_WINDOW_SECONDS,
    ):
        self.next_track_id = 1
        self.tracks: dict[int, VehicleTrack] = {}
        self.retired_tracks: list[VehicleTrack] = []
        self.max_disappeared = max_disappeared
        self.min_displacement = min_displacement
        self.geometry = geometry or CameraGeometry()
        self.reid_window_sec = reid_window_sec
        self.frame_peak_queue = 0
        self.queue_samples: list[int] = []
        self.frame_width = 1280
        self.frame_height = 720
        self.approach_corridor: Optional[tuple[float, float]] = None
        # Counting zone (pixel polygon in tracker coordinates). None keeps the legacy corridor filters.
        self.zone: Optional[np.ndarray] = None
        self.zone_source: Optional[str] = None
        self.divider: Optional[tuple] = None
        self.zone_queue_samples: list[int] = []
        self._det_label: Optional[str] = None

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _predict(tr: VehicleTrack, dt: float) -> tuple[float, float]:
        dt = min(dt, 3.0)  # do not extrapolate far beyond a short occlusion
        return tr.centroid[0] + tr.velocity[0] * dt, tr.centroid[1] + tr.velocity[1] * dt

    def _association_cost(self, tr: VehicleTrack, det_box: list[int], det_c: tuple[float, float],
                          timestamp_sec: float, w: int, diag: float) -> float:
        dt = max(0.0, timestamp_sec - tr.last_seen_sec)
        scale = max(1.0, dt / REFERENCE_SAMPLE_INTERVAL)
        px, py = self._predict(tr, dt)
        dist = math.hypot(px - det_c[0], py - det_c[1])
        dx = abs(px - det_c[0])
        # Identity gating: a track never jumps onto a vehicle of a very different size or kind
        # (a near car cannot become a far-away bike), which kept re-labelling distant vehicles
        # as "counted" and made counted vehicles look like they were moving the wrong way.
        if not _compatible_shapes(tr, det_box, tr.label, self._det_label, scale):
            return 999.0
        # A vehicle travels only a few of its own lengths between samples
        if dist > _DISTK * math.sqrt(_box_area(tr.box)) * math.sqrt(scale) + 0.03 * diag:
            return 999.0
        # Spatial gating (scaled with elapsed time): prevents median / screen-edge jumps
        if dist > min(0.45 * diag, 0.12 * diag * scale) or dx > min(0.40 * w, 0.10 * w * scale):
            return 999.0
        sx, sy = px - tr.centroid[0], py - tr.centroid[1]
        pred_box = [tr.box[0] + sx, tr.box[1] + sy, tr.box[2] + sx, tr.box[3] + sy]
        iou = compute_iou(pred_box, det_box)
        cost = (1.0 - iou) * 0.7 + min(1.0, (dist / diag) * 4.0 / scale) * 0.3
        return cost

    def _new_track(self, det: dict, centroid: tuple[float, float], timestamp_sec: float) -> VehicleTrack:
        tid = self.next_track_id
        self.next_track_id += 1
        direction = det.get("direction")
        return VehicleTrack(
            track_id=tid,
            label=det["class"],
            box=list(det["box"]),
            centroid=centroid,
            confidence=det["confidence"],
            first_seen_sec=timestamp_sec,
            last_seen_sec=timestamp_sec,
            initial_centroid=centroid,
            history=[(timestamp_sec, centroid)],
            disappeared=0,
            total_displacement=0.0,
            is_stationary=True,
            is_cross_traffic=False,
            is_opposing=False,
            is_approach_target=True,
            hits=1,
            direction=direction,
            direction_votes=[direction] if direction else [],
        )

    def _apply_match(self, tr: VehicleTrack, det: dict, centroid: tuple[float, float],
                     timestamp_sec: float, effective_min_disp: float) -> None:
        dt = timestamp_sec - tr.last_seen_sec
        if dt > 1e-6:
            vx = (centroid[0] - tr.centroid[0]) / dt
            vy = (centroid[1] - tr.centroid[1]) / dt
            if tr.hits <= 1:
                tr.velocity = (vx, vy)
            else:
                tr.velocity = (0.5 * tr.velocity[0] + 0.5 * vx, 0.5 * tr.velocity[1] + 0.5 * vy)
        tr.box = list(det["box"])
        tr.centroid = centroid
        tr.confidence = max(tr.confidence, det["confidence"])
        tr.last_seen_sec = timestamp_sec
        tr.disappeared = 0
        tr.hits += 1
        tr.history.append((timestamp_sec, centroid))
        direction = det.get("direction")
        if direction and len(tr.direction_votes) < 3:
            tr.direction_votes.append(direction)
            tr.direction = Counter(tr.direction_votes).most_common(1)[0][0]

        dx = centroid[0] - tr.initial_centroid[0]
        dy = centroid[1] - tr.initial_centroid[1]
        tr.total_displacement = math.hypot(dx, dy)
        if tr.total_displacement >= effective_min_disp:
            tr.is_stationary = False

    def _try_revive(self, det: dict, centroid: tuple[float, float], timestamp_sec: float,
                    w: int, diag: float) -> Optional[VehicleTrack]:
        """Re-attach a detection to a vehicle retired a moment ago (long occlusion)."""
        best, best_cost = None, MAX_MATCH_COST
        for tr in reversed(self.retired_tracks[-200:]):
            if timestamp_sec - tr.last_seen_sec > self.reid_window_sec:
                continue
            self._det_label = det["class"]
            cost = self._association_cost(tr, det["box"], centroid, timestamp_sec, w, diag)
            if cost < best_cost:
                best, best_cost = tr, cost
        if best is not None:
            self.retired_tracks.remove(best)
        return best

    # ------------------------------------------------------------------- update
    def update(self, detections: list[dict], timestamp_sec: float, frame_shape: tuple[int, int]) -> list[VehicleTrack]:
        """
        Update tracker with new detections from current sampled frame.
        detections format: list of dicts with 'box', 'class', 'confidence' (and optional 'direction')
        """
        h, w = frame_shape[:2]
        self.frame_width = w
        self.frame_height = h
        diag = math.hypot(w, h)
        effective_min_disp = max(self.min_displacement, 0.025 * diag)

        det_centroids = [((d["box"][0] + d["box"][2]) / 2.0, (d["box"][1] + d["box"][3]) / 2.0) for d in detections]
        track_ids = list(self.tracks.keys())
        matched_tracks: set[int] = set()
        matched_dets: set[int] = set()
        current_stationary = 0

        if track_ids and detections:
            costs = np.full((len(track_ids), len(detections)), 999.0)
            for r, tid in enumerate(track_ids):
                tr = self.tracks[tid]
                for c, det in enumerate(detections):
                    self._det_label = det["class"]
                    costs[r, c] = self._association_cost(tr, det["box"], det_centroids[c], timestamp_sec, w, diag)
            for r, c in linear_assignment(costs):
                if costs[r, c] > MAX_MATCH_COST:
                    continue
                tr = self.tracks[track_ids[r]]
                self._apply_match(tr, detections[c], det_centroids[c], timestamp_sec, effective_min_disp)
                detections[c]["_track_id"] = tr.track_id
                if tr.is_stationary:
                    current_stationary += 1
                matched_tracks.add(r)
                matched_dets.add(c)

        # Unmatched tracks: occluded or left the scene
        for r, tid in enumerate(track_ids):
            if r in matched_tracks:
                continue
            tr = self.tracks[tid]
            tr.disappeared += 1
            if tr.disappeared > self.max_disappeared:
                self.retired_tracks.append(tr)
                del self.tracks[tid]

        # Unmatched detections: revive a just-retired vehicle or register a new one
        for c, det in enumerate(detections):
            if c in matched_dets:
                continue
            if len(self.tracks) >= MAX_TRACKER_TRACKS:
                break
            centroid = det_centroids[c]
            revived = self._try_revive(det, centroid, timestamp_sec, w, diag) if self.retired_tracks else None
            if revived is not None:
                self._apply_match(revived, det, centroid, timestamp_sec, effective_min_disp)
                self.tracks[revived.track_id] = revived
                det["_track_id"] = revived.track_id
                if revived.is_stationary:
                    current_stationary += 1
                continue
            tr = self._new_track(det, centroid, timestamp_sec)
            self.tracks[tr.track_id] = tr
            det["_track_id"] = tr.track_id
            current_stationary += 1

        if self.zone is not None:
            # Queue = vehicles behind the stop line that are (nearly) standing still in this frame
            slow = 0.03 * diag  # px per second
            in_zone_queue = 0
            for tr in self.tracks.values():
                if tr.disappeared:
                    continue
                contact = box_contact_point(tr.box)
                if on_other_side(self.divider, *contact, margin=0.02 * w):
                    tr.other_side_hits += 1
                if point_in_zone(self.zone, *contact):
                    if tr.zone_first_y is None:
                        tr.zone_first_y = float(contact[1])
                    tr.zone_last_y = float(contact[1])
                    tr.zone_hits += 1
                    if cv2.pointPolygonTest(self.zone.astype(np.float32).reshape(-1, 1, 2),
                                            (float(contact[0]), float(contact[1])), True) >= _DEEP_MARGIN * h:
                        tr.zone_deep_hits += 1
                    tr.zone_conf_max = max(tr.zone_conf_max, tr.confidence)
                    if tr.hits >= 2 and math.hypot(*tr.velocity) < slow:
                        in_zone_queue += 1
            self.zone_queue_samples.append(in_zone_queue)

        self.queue_samples.append(current_stationary)
        self.frame_peak_queue = max(self.frame_peak_queue, current_stationary)
        return list(self.tracks.values())

    def all_tracks(self) -> list[VehicleTrack]:
        return list(self.tracks.values()) + self.retired_tracks

    def get_summary(self, video_duration_sec: float) -> dict:
        """
        Calculates directional traffic metrics filtered specifically for the
        monitored approach roadway (isolating queueing and discharging vehicles from
        opposing traffic across the median and cross-traffic through the intersection).
        """
        if self.zone is not None:
            return self._zone_summary(video_duration_sec)

        all_tracks = self.all_tracks()
        w = float(self.frame_width)
        h = float(self.frame_height)
        diag = math.hypot(w, h)
        effective_min_disp = max(self.min_displacement, 0.025 * diag)

        # 1. Approach roadway boundaries and cross-traffic isolation.
        # The layout comes from CameraGeometry (configurable per camera; defaults keep the
        # original assumption of an approach road left of a median at 60% of the width and a
        # stop-line horizon at 30% of the height). With filters disabled only the
        # motion-based filters below are applied.
        geo = self.geometry
        corridor_x1, corridor_x2 = geo.corridor(w)
        horizon_y_bound = geo.horizon_y * h

        for tr in all_tracks:
            dx = tr.centroid[0] - tr.initial_centroid[0]
            dy = tr.centroid[1] - tr.initial_centroid[1]
            disp = math.hypot(dx, dy)

            # Transient noise filter (single low-confidence sighting)
            if tr.hits < 2 and tr.confidence < 0.45:
                tr.is_opposing = True
                tr.is_approach_target = False
                continue

            if not geo.filters_enabled:
                # Motion-only cross-traffic test: strongly lateral movement
                if disp >= effective_min_disp and abs(dx) > 2.0 * max(abs(dy), 1.0):
                    tr.is_cross_traffic = True
                    tr.is_approach_target = False
                continue

            # Lateral cross-traffic crossing the intersection horizontally in the junction area
            cross_y = geo.cross_traffic_y * h
            if disp >= effective_min_disp and abs(dx) > 1.35 * max(abs(dy), 1.0) and (tr.initial_centroid[1] < cross_y or tr.centroid[1] < cross_y):
                tr.is_cross_traffic = True
                tr.is_approach_target = False

            # Opposing / exit road across the central median divider
            outside_now = not (corridor_x1 <= tr.centroid[0] <= corridor_x2)
            outside_start = not (corridor_x1 <= tr.initial_centroid[0] <= corridor_x2)
            if (outside_now and outside_start) or (
                geo.approach_side == "left" and (tr.centroid[0] > corridor_x2 or tr.initial_centroid[0] > corridor_x2)
            ) or (
                geo.approach_side == "right" and (tr.centroid[0] < corridor_x1 or tr.initial_centroid[0] < corridor_x1)
            ):
                tr.is_opposing = True
                tr.is_approach_target = False

            # Distant background beyond intersection stopline horizon
            if tr.centroid[1] < horizon_y_bound and tr.initial_centroid[1] < horizon_y_bound:
                tr.is_opposing = True
                tr.is_approach_target = False

        self.approach_corridor = (corridor_x1, corridor_x2)

        corridor_x1, corridor_x2 = self.approach_corridor

        # 4. Determine approach vertical flow direction from approach vehicles
        moving_approach = [
            tr for tr in all_tracks
            if not tr.is_stationary and not tr.is_cross_traffic and not tr.is_opposing
            and corridor_x1 <= tr.centroid[0] <= corridor_x2
        ]
        sum_dy = 0.0
        for tr in moving_approach:
            dy = tr.centroid[1] - tr.initial_centroid[1]
            if abs(dy) >= effective_min_disp:
                sum_dy += (1.0 if dy > 0 else -1.0)

        dominant_flow_sign = 1.0 if sum_dy >= 0 else -1.0
        opposing_disp_thresh = max(self.min_displacement, 0.03 * diag)

        # 5. Filter opposing traffic across the median divider
        for tr in all_tracks:
            if tr.is_cross_traffic or tr.is_opposing:
                continue

            dy = tr.centroid[1] - tr.initial_centroid[1]
            # If moving significantly in the reverse direction of approach flow
            if tr.total_displacement >= opposing_disp_thresh and (dy * dominant_flow_sign) < -opposing_disp_thresh:
                tr.is_opposing = True
                tr.is_approach_target = False
                continue

            # If vehicle centroid lies outside the monitored approach corridor
            cx = tr.centroid[0]
            if self.geometry.filters_enabled and (cx < (corridor_x1 - 0.04 * w) or cx > (corridor_x2 + 0.04 * w)):
                tr.is_opposing = True
                tr.is_approach_target = False
                continue

            tr.is_approach_target = True

        # 6. Monitored approach tracks
        approach_tracks = [tr for tr in all_tracks if tr.is_approach_target and not tr.is_cross_traffic and not tr.is_opposing]

        # Graceful fallback: retain valid tracks if corridor filtering was overly strict
        if not approach_tracks:
            approach_tracks = [tr for tr in all_tracks if not tr.is_cross_traffic] or all_tracks

        total_unique = len(approach_tracks)
        moving_count = sum(1 for tr in approach_tracks if not tr.is_stationary)
        stationary_count = total_unique - moving_count

        avg_queue = float(np.mean(self.queue_samples)) if self.queue_samples else 0.0
        peak_queue = min(self.frame_peak_queue, total_unique) if total_unique > 0 else 0

        dur = max(video_duration_sec, 1.0)
        flow_rate_per_min = (total_unique / dur) * 60.0

        # In traffic signal control, the approach demand represents the verified unique vehicle count
        # monitored on that approach roadway (bounded within valid operational vehicle count limits).
        if total_unique == 0:
            demand = 0
        else:
            demand = max(1, min(MAX_VEHICLE_COUNT, total_unique))

        return {
            "unique_vehicles": total_unique,
            "moving_vehicles": moving_count,
            "stationary_vehicles": stationary_count,
            "peak_queue": peak_queue,
            "average_queue": round(avg_queue, 1),
            "flow_rate_per_min": round(flow_rate_per_min, 1),
            "duration_seconds": round(video_duration_sec, 1),
            "effective_demand": demand,
            "cross_traffic_filtered": sum(1 for tr in all_tracks if tr.is_cross_traffic),
            "opposing_traffic_filtered": sum(1 for tr in all_tracks if tr.is_opposing),
        }


def _zone_summary_impl(self: "CentroidIoUTracker", video_duration_sec: float) -> dict:
    """
    Count only vehicles on this approach that were seen behind the stop line
    (inside the counting zone). Vehicles beyond the zebra crossing, on the cross
    street or on the opposite carriageway never enter the zone and are ignored.
    """
    all_tracks = self.all_tracks()
    h = float(self.frame_height)
    diag = math.hypot(float(self.frame_width), h)
    move_thresh = max(self.min_displacement, 0.04 * diag)

    clip_start = min((tr.first_seen_sec for tr in all_tracks), default=0.0)
    clip_end = max((tr.last_seen_sec for tr in all_tracks), default=0.0)

    def in_zone_enough(tr: VehicleTrack) -> bool:
        # Mostly across the divider: an other-side vehicle that only strayed into the zone
        if tr.other_side_hits and tr.other_side_hits >= tr.zone_hits:
            return False
        # A vehicle only grazing the border of the zone (cross traffic or a far vehicle beyond the
        # zebra crossing) is not counted: it must have been seen clearly inside the zone.
        if tr.zone_deep_hits == 0:
            return False
        # Two sightings inside the zone, or one confident sighting of a vehicle that was only on
        # screen at the very start or very end of the clip. A single sighting in the middle of the
        # clip is a flicker or a duplicate box, not a vehicle that waited behind the stop line.
        if tr.zone_hits >= _MIN_ZONE_HITS:
            return True
        at_edge = _ONE_SIGHTING_ANYWHERE or tr.first_seen_sec <= clip_start + 1e-6 or tr.last_seen_sec >= clip_end - 1e-6
        return _ONE_SIGHTING_OK and tr.zone_hits >= 1 and tr.zone_conf_max >= _ONE_SIGHTING_CONF and at_edge

    candidates = [tr for tr in all_tracks if in_zone_enough(tr)]

    # Approach traffic direction: the dominant vertical motion of moving zone vehicles.
    votes = 0.0
    def zone_dy(tr: VehicleTrack) -> float:
        # Travel measured inside the counting zone only (immune to a track drifting out of it)
        if tr.zone_first_y is not None and tr.zone_last_y is not None:
            return tr.zone_last_y - tr.zone_first_y
        return tr.centroid[1] - tr.initial_centroid[1]

    for tr in candidates:
        dy = zone_dy(tr)
        if abs(dy) >= move_thresh:
            votes += 1.0 if dy > 0 else -1.0
    flow_sign = 1.0 if votes > 0 else -1.0  # default: approach vehicles drive away from the camera

    approach: list[VehicleTrack] = []
    for tr in all_tracks:
        tr.is_approach_target = False
        if tr not in candidates:
            tr.is_opposing = True
            continue
        dy = zone_dy(tr)
        if votes != 0 and abs(dy) >= move_thresh and dy * flow_sign < 0:
            tr.is_opposing = True  # moving against the approach flow: opposite carriageway
            continue
        tr.is_opposing = False
        tr.is_cross_traffic = False
        tr.is_approach_target = True
        approach.append(tr)

    total_unique = min(len(approach), MAX_VEHICLE_COUNT)
    moving = sum(1 for tr in approach if not tr.is_stationary)
    samples = self.zone_queue_samples or [0]
    peak_queue = min(max(samples), total_unique)
    dur = max(video_duration_sec, 1.0)
    return {
        "unique_vehicles": total_unique,
        "moving_vehicles": moving,
        "stationary_vehicles": total_unique - moving,
        "peak_queue": peak_queue,
        "average_queue": round(float(np.mean(samples)), 1),
        "flow_rate_per_min": round(total_unique / dur * 60.0, 1),
        "duration_seconds": round(video_duration_sec, 1),
        "effective_demand": total_unique,
        "cross_traffic_filtered": 0,
        "opposing_traffic_filtered": sum(1 for tr in all_tracks if tr.is_opposing),
        "counting_zone": self.zone_source,
    }


CentroidIoUTracker._zone_summary = _zone_summary_impl


def validate_directional_video(path: Path) -> tuple[int, int, float, int, float]:
    """
    Validates a video file against safety parameters:
    - Path safety and existence
    - Container magic bytes
    - Decodability via OpenCV
    - Resolution bounds (width <= 3840, height <= 2160, total pixels <= 8.3 MP)
    - FPS bounds (0 < fps <= 120)
    - Frame count bounds (0 < frames <= 7200)
    - Duration bounds (2.0s <= duration <= 120.0s)
    Returns: (width, height, fps, frame_count, duration)
    """
    if not path.is_file():
        raise ValueError(f"Video file does not exist: {path.name}")

    file_size = path.stat().st_size
    if file_size == 0:
        raise ValueError("Video file is empty (0 bytes).")

    with path.open("rb") as f:
        header = f.read(32)
    ext = path.suffix.lower()
    if not verify_magic_bytes(header, ext):
        raise ValueError(f"File magic signature does not match {ext} video container. Fake or corrupted file.")

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError("OpenCV could not open video container. Codec unsupported or corrupted.")

    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        if width <= 0 or height <= 0:
            raise ValueError("Video contains invalid zero-dimension frames.")
        if width > 3840 or height > 2160 or (width * height) > MAX_DECODED_PIXELS:
            raise ValueError(f"Video resolution ({width}x{height}) exceeds safety limit (max 3840x2160 UHD).")
        if fps <= 0 or fps > 120.0:
            raise ValueError(f"Invalid frame rate ({fps} fps). Must be between 1 and 120 fps.")
        if frame_count <= 0:
            raise ValueError("Video contains no readable frames.")
        if frame_count > 7200:
            raise ValueError(f"Video frame count ({frame_count}) exceeds maximum allowed limit (7200 frames).")

        duration = frame_count / fps
        if duration < MIN_VIDEO_DURATION_SECONDS:
            raise ValueError(f"Video duration ({duration:.1f}s) is too short. Minimum duration is {MIN_VIDEO_DURATION_SECONDS}s.")
        if duration > MAX_VIDEO_DURATION_CAP:
            raise ValueError(f"Video duration ({duration:.1f}s) exceeds maximum 120s limit.")

        # Test frame reading at first frame and middle frame to detect container corruption
        ret, frame = cap.read()
        if not ret or frame is None:
            raise ValueError("Video initial frame decode failed. File is truncated or malformed.")

        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_count // 2)
        ret, frame = cap.read()
        if not ret or frame is None:
            raise ValueError("Video middle frame decode failed. File is truncated or corrupted.")

        return width, height, fps, frame_count, duration
    finally:
        cap.release()


def _analyse_directional_video_clip_impl(
    video_path: Path,
    direction: str,
    output_dir: Path,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
    cancellation_check: Optional[Callable[[], bool]] = None,
    max_inference_dim: int = MAX_INFERENCE_DIMENSION,
    batch_size: Optional[int] = None,
    geometry: Optional[CameraGeometry] = None,
) -> dict:
    """
    Process a single directional video clip using bounded-memory streaming inference:
    - Decodes frames incrementally without accumulating the clip in RAM
    - Validates every decoded frame (dimensions, channels, dtype, pixel count)
    - Dynamically resizes frames to bounded inference resolution (preserving aspect ratio)
    - Batches frames in small, bounded chunks (4-8 frames) through YOLO
    - Updates CentroidIoUTracker incrementally per batch and immediately discards processed arrays
    - Retains only ONE single representative frame in memory for annotation output
    - Coordinates are mapped with scale invariance, preventing OOM even under 4K video
    """
    norm_dir = direction.capitalize()
    if norm_dir not in DIRECTIONS:
        raise ValueError(f"Invalid direction '{direction}'. Must be one of: {', '.join(DIRECTIONS)}")

    if cancellation_check and cancellation_check():
        raise OperationCancelledError(f"Video processing cancelled during {norm_dir} analysis before opening.")

    orig_w, orig_h, native_fps, frame_count, duration = validate_directional_video(video_path)

    # Compute bounded inference resolution (e.g. max 1280px maintaining aspect ratio)
    target_w, target_h, scale_x, scale_y = compute_inference_dimensions(orig_w, orig_h, max_inference_dim)
    is_low_res = orig_w < 640
    if is_low_res:
        target_w = min(max_inference_dim, orig_w * 2)
        target_h = min(max_inference_dim, orig_h * 2)
        scale_x = orig_w / float(target_w)
        scale_y = orig_h / float(target_h)
    needs_resize = (orig_w != target_w or orig_h != target_h)
    infer_conf = min(_DETECT_CONF, 0.14) if is_low_res else _DETECT_CONF

    model = _get_model()
    set_inference_priority()

    sample_fps = max(float(sample_fps), _MIN_SAMPLE_FPS)
    frame_interval = max(1, int(round(native_fps / sample_fps)))
    target_indices_list = list(range(0, frame_count, frame_interval))
    if not target_indices_list:
        target_indices_list = [0]

    # Enforce upper bound on sampled frames per clip to guard against extreme duration/FPS
    if len(target_indices_list) > MAX_SAMPLED_FRAMES_PER_CLIP:
        stride = math.ceil(len(target_indices_list) / MAX_SAMPLED_FRAMES_PER_CLIP)
        target_indices_list = target_indices_list[::stride]
    target_indices = set(target_indices_list)

    # Keep tracks alive through ~MAX_DISAPPEARED_SECONDS of occlusion, whatever the sampling rate
    sample_interval_sec = max(1e-3, (target_indices_list[1] - target_indices_list[0]) / native_fps) if len(target_indices_list) > 1 else 1.0
    max_disappeared = max(MAX_DISAPPEARED_FRAMES, int(math.ceil(MAX_DISAPPEARED_SECONDS / sample_interval_sec)))
    geometry = geometry or load_camera_geometry(norm_dir)
    tracker = CentroidIoUTracker(max_disappeared=max_disappeared, geometry=geometry)
    is_overhead = (orig_w / float(orig_h)) <= 1.35

    # Counting zone: the approach lanes behind the zebra crossing (stop line).
    zone_frames: list[np.ndarray] = []
    if not geometry.approach_zone and geometry.auto_detect_stop_line:
        probe = cv2.VideoCapture(str(video_path))
        try:
            for idx in np.linspace(0, max(0, frame_count - 1), min(16, max(1, frame_count))).astype(int):
                if cancellation_check and cancellation_check():
                    raise OperationCancelledError(f"Video processing cancelled during {norm_dir} analysis.")
                probe.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
                ok, probe_frame = probe.read()
                if ok and probe_frame is not None:
                    zone_frames.append(cv2.resize(probe_frame, (target_w, target_h), interpolation=cv2.INTER_AREA))
        finally:
            probe.release()
    zone, zone_source = resolve_counting_zone(geometry, zone_frames, target_w, target_h)
    zone_frames.clear()
    tracker.zone = zone
    tracker.zone_source = zone_source
    tracker.divider = side_divider(geometry, zone, zone_source)

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"Could not open video: {video_path.name}")

    # Concurrency and batch size configuration
    cpu_cores = os.cpu_count() or 4
    actual_batch_size = batch_size or (4 if cpu_cores <= 4 else MAX_INFERENCE_BATCH_SIZE)

    # The preview shows the sampled frame with the most vehicles behind the stop line.
    best_zone_count = -1
    representative_frame: Optional[np.ndarray] = None
    rep_detections: list[dict] = []

    sampled_count = 0
    curr_batch_frames: list[np.ndarray] = []
    curr_batch_meta: list[tuple[float, int]] = []  # (timestamp_sec, f_idx)

    def _flush_batch() -> None:
        nonlocal rep_detections, representative_frame, best_zone_count
        if not curr_batch_frames:
            return

        if cancellation_check and cancellation_check():
            raise OperationCancelledError(f"Video processing cancelled during {norm_dir} analysis.")

        # Vectorized batch YOLO inference with PyTorch inference mode (zero autograd tracking memory)
        inference_ctx = torch.inference_mode() if torch is not None else nullcontext()
        with inference_ctx:
            with get_inference_lock():
                res_chunk = model.predict(
                    curr_batch_frames,
                    verbose=False,
                    classes=DETECTION_CLASS_IDS,
                    conf=infer_conf,
                    imgsz=VIDEO_INFERENCE_IMGSZ,
                    batch=len(curr_batch_frames),
                )

        min_box_dim = max(_MIN_BOX_FLOOR, int(round(_MIN_BOX_BASE * (target_w / 1280.0))))

        for res, frame_img, (timestamp_sec, f_idx) in zip(res_chunk, curr_batch_frames, curr_batch_meta):
            frame_candidates = []
            for b in res.boxes:
                cls_id = int(b.cls[0].item())
                raw_label = res.names[cls_id]
                conf = float(b.conf[0].item())
                box = [int(v) for v in b.xyxy[0].tolist()]

                # Avoid pedestrians (class 0)
                if cls_id == 0:
                    continue

                # Only count road vehicles. COCO "cell phone" (67) is how YOLO often labels a
                # car seen from directly above, so it is treated as a car only for overhead
                # (near-square) cameras and discarded for street-level cameras.
                if cls_id == 67:
                    if not is_overhead:
                        continue
                    label = "car"
                elif raw_label in VEHICLE_CLASSES:
                    label = raw_label
                else:
                    continue

                # Distant background is no longer dropped here: a vehicle first seen near the
                # horizon and driving towards the camera must keep one track. Background tracks
                # that never come closer are removed later by CentroidIoUTracker.get_summary().

                # Filter extreme aspect ratios (e.g. power lines or pavement markings)
                bw = box[2] - box[0]
                bh = box[3] - box[1]
                if bw <= min_box_dim or bh <= min_box_dim:
                    continue
                aspect = bw / float(bh)
                touches_edge = box[0] <= 2 or box[1] <= 2 or box[2] >= target_w - 3 or box[3] >= target_h - 3
                max_aspect = max(4.5, _EDGE_ASPECT) if touches_edge else 4.5
                min_aspect = 1.0 / max_aspect if touches_edge else 0.25
                if aspect < min_aspect or aspect > max_aspect:
                    continue

                orig_box = scale_box_to_original(box, scale_x, scale_y, orig_w=orig_w, orig_h=orig_h)

                frame_candidates.append({
                    "box": box,
                    "orig_box": orig_box,
                    "class": label,
                    "confidence": conf,
                    "direction": norm_dir,
                })

            # Suppress duplicates
            accepted_frame_dets = []
            for cand in sorted(frame_candidates, key=lambda item: item["confidence"], reverse=True):
                if any(_is_duplicate_or_enclosed(cand["box"], prev["box"]) for prev in accepted_frame_dets):
                    continue
                accepted_frame_dets.append(cand)

            # Update tracker incrementally
            tracker.update(accepted_frame_dets, timestamp_sec, (target_h, target_w))

            zone_count = sum(1 for d in accepted_frame_dets if point_in_zone(zone, *box_contact_point(d["box"])))
            if zone_count > best_zone_count:
                best_zone_count = zone_count
                representative_frame = frame_img.copy()
                rep_detections = accepted_frame_dets

        # Promptly release batch memory
        curr_batch_frames.clear()
        curr_batch_meta.clear()

    try:
        f_idx = 0
        while f_idx < frame_count:
            if cancellation_check and cancellation_check():
                raise OperationCancelledError(f"Video processing cancelled during {norm_dir} analysis.")

            if f_idx in target_indices:
                ret, frame = cap.read()
                if not ret or frame is None:
                    break

                # Strict frame-level validation
                validate_decoded_frame(frame, max_w=MAX_FRAME_WIDTH, max_h=MAX_FRAME_HEIGHT)

                # Resize to bounded resolution if necessary
                if needs_resize:
                    proc_frame = cv2.resize(frame, (target_w, target_h), interpolation=cv2.INTER_AREA)
                    del frame  # Immediately release full-resolution frame buffer
                else:
                    proc_frame = frame

                curr_batch_frames.append(proc_frame)
                curr_batch_meta.append((f_idx / native_fps, f_idx))
                sampled_count += 1

                if len(curr_batch_frames) >= actual_batch_size:
                    _flush_batch()
            else:
                # Fast forward frame grab without uncompressed decode overhead
                if not cap.grab():
                    break
            f_idx += 1

        # Process any remaining frames in trailing partial batch
        if curr_batch_frames:
            _flush_batch()
    finally:
        cap.release()
        curr_batch_frames.clear()
        curr_batch_meta.clear()

    if sampled_count == 0:
        raise ValueError("Could not extract any valid sampled frames from the video.")

    if representative_frame is None:
        raise ValueError("Could not extract representative frame from the video.")

    summary = tracker.get_summary(duration)

    # Preview shows exactly the vehicles that were counted (behind the stop line on this approach)
    counted_ids = {tr.track_id for tr in tracker.all_tracks() if tr.is_approach_target and not tr.is_opposing}
    approach_detections_for_viz = [
        {k: v for k, v in d.items() if k != "_track_id"}
        for d in rep_detections
        if d.get("_track_id") in counted_ids and _near_zone(zone, d["box"], target_h)
    ]

    # Generate annotated frame with directional tags and track stats
    annotated_filename = f"{video_path.stem}-{norm_dir.lower()}-annotated.jpg"
    annotated_path = output_dir / annotated_filename
    _write_video_annotated_frame(
        representative_frame, approach_detections_for_viz, norm_dir, summary, annotated_path, zone=zone, zone_source=zone_source
    )

    return {
        "direction": norm_dir,
        "metrics": summary,
        "effective_demand": summary["effective_demand"],
        "annotated_filename": annotated_filename,
        "sampled_frames": sampled_count,
        "detections": approach_detections_for_viz,
        "camera_geometry": {
            "median_x": geometry.median_x,
            "horizon_y": geometry.horizon_y,
            "approach_side": geometry.approach_side,
            "filters_enabled": geometry.filters_enabled,
            "counting_zone": zone_source,
            "zone_polygon": [[round(float(x) / target_w, 3), round(float(y) / target_h, 3)] for x, y in zone],
        },
    }


# --------------------------------------------------------------------------------------
# Result cache: the same video analysed again with the same settings is answered instantly
# --------------------------------------------------------------------------------------
_RESULT_CACHE_ON = os.environ.get('URBANFLOW_RESULT_CACHE', '1') != '0'
_RESULT_CACHE_VERSION = 'v2'
_RESULT_CACHE_MAX_FILES = 400


def _result_cache_dir() -> Path:
    return Path(os.environ.get('URBANFLOW_RESULT_CACHE_DIR', str(Path(__file__).resolve().parent.parent / '.analysis_cache')))


def _file_stamp(p: Optional[Path]) -> str:
    try:
        st = Path(p).stat()
        return f"{Path(p).name}:{st.st_size}:{st.st_mtime_ns}"
    except Exception:
        return "none"


def _resolved_model_stamp() -> str:
    try:
        try:
            from services.detection import _available_model_path
        except ImportError:
            from backend.services.detection import _available_model_path
        return _file_stamp(_available_model_path())
    except Exception:
        env_p = os.environ.get('YOLO_MODEL_PATH', '')
        return _file_stamp(Path(env_p)) if env_p else 'default-model'


def _result_cache_key(video_path: Path, norm_dir: str, sample_fps: float, max_inference_dim: int, batch_size) -> str:
    import hashlib
    parts = [
        _RESULT_CACHE_VERSION, _file_stamp(video_path), norm_dir, f"{max(float(sample_fps), _MIN_SAMPLE_FPS):.3f}",
        str(max_inference_dim), str(batch_size), _file_stamp(_geometry_config_path()), _resolved_model_stamp(),
        str(VIDEO_INFERENCE_IMGSZ), str(_DEEP_MARGIN), str(_RATIO0), str(_DISTK), str(_ONE_SIGHTING_OK), str(_MIN_ZONE_HITS),
        str(_ONE_SIGHTING_CONF), str(_ONE_SIGHTING_ANYWHERE), str(_DETECT_CONF), str(_MIN_BOX_BASE), str(_MIN_BOX_FLOOR), str(_EDGE_ASPECT),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]


def analyse_directional_video_clip(
    video_path: Path,
    direction: str,
    output_dir: Path,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
    cancellation_check: Optional[Callable[[], bool]] = None,
    max_inference_dim: int = MAX_INFERENCE_DIMENSION,
    batch_size: Optional[int] = None,
    geometry: Optional[CameraGeometry] = None,
) -> dict:
    """Analyse one approach video. Identical results for the same video + settings are served from a small
    on-disk cache (set URBANFLOW_RESULT_CACHE=0 to turn this off)."""
    use_cache = _RESULT_CACHE_ON and geometry is None
    key = None
    if use_cache:
        try:
            norm_dir = direction.capitalize()
            key = _result_cache_key(Path(video_path), norm_dir, sample_fps, max_inference_dim, batch_size)
            cdir = _result_cache_dir()
            cfile = cdir / f"{key}.json"
            if cfile.is_file():
                result = json.loads(cfile.read_text(encoding='utf-8'))
                jpg = cdir / f"{key}.jpg"
                dest = Path(output_dir) / result["annotated_filename"]
                if jpg.is_file():
                    Path(output_dir).mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(jpg, dest)
                    os.utime(cfile, None)
                    LOGGER.info("Result cache hit for %s (%s)", norm_dir, Path(video_path).name)
                    return result
        except Exception as exc:  # a broken cache entry must never break an analysis
            LOGGER.warning("Result cache read skipped: %s", exc)
            key = None if key is None else key
    result = _analyse_directional_video_clip_impl(
        video_path, direction, output_dir, sample_fps, cancellation_check, max_inference_dim, batch_size, geometry
    )
    if use_cache and key:
        try:
            cdir = _result_cache_dir()
            cdir.mkdir(parents=True, exist_ok=True)
            src = Path(output_dir) / result["annotated_filename"]
            if src.is_file():
                shutil.copyfile(src, cdir / f"{key}.jpg")
                tmp = cdir / f"{key}.json.tmp"
                tmp.write_text(json.dumps(result), encoding='utf-8')
                os.replace(tmp, cdir / f"{key}.json")
                files = sorted(cdir.glob('*.json'), key=lambda f: f.stat().st_mtime)
                for old in files[:-_RESULT_CACHE_MAX_FILES]:
                    old.unlink(missing_ok=True); (cdir / (old.stem + '.jpg')).unlink(missing_ok=True)
        except Exception as exc:
            LOGGER.warning("Result cache write skipped: %s", exc)
    return result


def _near_zone(zone: Optional[np.ndarray], box: list, frame_h: float) -> bool:
    """Preview filter: the vehicle touches the road inside the counting zone, or just in front of the
    zebra crossing (a long bus stopped on the crossing has its rear wheels behind the zone edge)."""
    x, y = box_contact_point(box)
    return point_in_zone(zone, x, y) or point_in_zone(zone, x, y + 0.09 * float(frame_h))


def _write_video_annotated_frame(
    frame: np.ndarray,
    detections: list[dict],
    direction: str,
    summary: dict,
    output_path: Path,
    zone: Optional[np.ndarray] = None,
    zone_source: Optional[str] = None,
) -> None:
    """Renders monitored approach vehicles with directional badges and video flow metrics overlay."""
    annotated = frame.copy()
    if zone is not None:
        draw_counting_zone(annotated, zone, zone_source or "zone")
    color = DIRECTION_COLORS_BGR.get(direction, (40, 210, 160))

    for det in detections:
        x1, y1, x2, y2 = det["box"]
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        label = f"{det['class']} {det['confidence']:.0%}"
        (label_w, label_h), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        tag_y1 = max(0, y1 - label_h - 6)
        cv2.rectangle(annotated, (x1, tag_y1), (min(frame.shape[1], x1 + label_w + 8), tag_y1 + label_h + 6), color, -1)
        cv2.putText(
            annotated,
            label,
            (x1 + 4, tag_y1 + label_h + 1),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

    # Add HUD information bar at top of frame
    hud_text = (
        f"{direction.upper()} approach | Counted behind stop line: {summary['unique_vehicles']} | "
        f"Peak queue: {summary['peak_queue']} | Arrivals: {summary['flow_rate_per_min']}/min"
    )
    (tw, th), tb = cv2.getTextSize(hud_text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
    cv2.rectangle(annotated, (0, 0), (annotated.shape[1], th + 16), (20, 24, 33), -1)
    cv2.putText(annotated, hud_text, (10, th + 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 220, 255), 1, cv2.LINE_AA)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output_path), annotated):
        raise RuntimeError(f"Could not write annotated video frame to {output_path}")


def analyse_multi_directional_videos(
    directional_paths: dict[str, Optional[Path]],
    output_dir: Path,
    cancellation_check: Optional[Callable[[], bool]] = None,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
) -> dict:
    """
    Coordinates multi-video directional traffic analysis across North, South, East, West.
    Utilizes concurrent multi-threading across CPU cores to process all camera approaches
    in parallel, reducing end-to-end processing time to milliseconds.
    Supports partial uploads with graceful fallback: missing directions are assigned
    zero vehicle demand floor (giving minimum green clearance).
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    directional_results = {}
    directional_demands = {d: 0 for d in DIRECTIONS}
    directional_metrics = {}
    combined_detections = []
    total_unique_all_directions = 0
    annotated_files = {}

    provided_approaches = {}
    for d in DIRECTIONS:
        vpath = directional_paths.get(d) or directional_paths.get(d.lower())
        if vpath and Path(vpath).is_file():
            provided_approaches[d] = Path(vpath)
        else:
            LOGGER.info("No video provided for approach: %s (Applying baseline minimum floor)", d)
            directional_demands[d] = 0
            directional_metrics[d] = {
                "unique_vehicles": 0,
                "moving_vehicles": 0,
                "stationary_vehicles": 0,
                "peak_queue": 0,
                "average_queue": 0.0,
                "flow_rate_per_min": 0.0,
                "duration_seconds": 0.0,
                "effective_demand": 0,
                "note": "No video provided; baseline minimum green allocated.",
            }

    if provided_approaches:
        if cancellation_check and cancellation_check():
            raise OperationCancelledError("Multi-directional video analysis was cancelled before starting workers.")
        configure_pytorch_threads()
        cpu_cores = os.cpu_count() or 4
        # Hardware-adaptive concurrency: on dual-core / quad-core edge devices (Core i3/i5 <= 4 cores),
        # throttle to 2 parallel workers to avoid thread thrashing and memory exhaustion.
        workers = min(2, len(provided_approaches)) if cpu_cores <= 4 else min(4, len(provided_approaches))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_dir = {
                executor.submit(
                    analyse_directional_video_clip,
                    path,
                    d,
                    output_dir,
                    sample_fps,
                    cancellation_check,
                ): d
                for d, path in provided_approaches.items()
            }
            for future in as_completed(future_to_dir):
                d = future_to_dir[future]
                res = future.result()
                directional_results[d] = res
                directional_demands[d] = res["effective_demand"]
                directional_metrics[d] = res["metrics"]
                combined_detections.extend(res["detections"])
                total_unique_all_directions += res["metrics"]["unique_vehicles"]
                annotated_files[d] = res["annotated_filename"]

    # Primary representative annotated filename (North, or first provided direction)
    primary_annotated = None
    for d in DIRECTIONS:
        if d in annotated_files:
            primary_annotated = annotated_files[d]
            break

    note = (
        f"Multi-video analysis across {len(annotated_files)} approach cameras. "
        f"Counted {total_unique_all_directions} unique vehicles behind the stop lines; vehicles beyond the "
        f"zebra crossing, on cross streets and on the opposite carriageway were excluded."
    )

    return {
        "counts": directional_demands,
        "total_count": total_unique_all_directions,
        "detections": combined_detections,
        "directional_metrics": directional_metrics,
        "annotated_filename": primary_annotated or "no-video-annotated.jpg",
        "annotated_files": annotated_files,
        "analysis_note": note,
        "analysis_provider": "local-yolo-multi-video-tracker",
    }


# --------------------------------------------------------------------------------------
# Single whole-junction video (one camera showing all approaches)
# --------------------------------------------------------------------------------------

def _junction_sample_indices(frame_count: int, native_fps: float, sample_fps: float, max_frames: int) -> list[int]:
    """Evenly spaced frame indices covering the whole clip."""
    if frame_count <= 1:
        return [0]
    duration = frame_count / native_fps
    wanted = int(math.ceil(duration * sample_fps))
    n = max(1, min(max_frames, wanted, frame_count))
    if n == 1:
        return [frame_count // 2]
    return sorted({int(round(i)) for i in np.linspace(0, frame_count - 1, n)})


def analyse_junction_video(
    video_path: Path,
    output_dir: Path,
    cancellation_check: Optional[Callable[[], bool]] = None,
    sample_fps: float = JUNCTION_VIDEO_SAMPLE_FPS,
    max_frames: int = JUNCTION_VIDEO_MAX_FRAMES,
) -> dict:
    """
    Analyse one junction video over its whole duration.

    Replaces the old single middle-frame snapshot:
    - samples frames evenly across the entire clip,
    - runs the same layout-aware detection as still images on every sampled frame
      (4-camera CCTV grid, aerial and perspective views, pedestrian suppression),
    - tracks vehicles between samples so each one is counted once, attributed to the
      approach it was first seen on,
    - writes an annotated copy of the busiest sampled frame.
    """
    def _cancelled(stage: str) -> None:
        if cancellation_check and cancellation_check():
            raise OperationCancelledError(f"Video analysis was cancelled {stage}.")

    _cancelled("before opening")
    model = _detection._get_model()

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        ext_label = video_path.suffix.upper().lstrip(".") or "video"
        raise ValueError(f"OpenCV could not open this {ext_label} video.")

    tracker: Optional[CentroidIoUTracker] = None
    representative_frame: Optional[np.ndarray] = None
    rep_detections: list[dict] = []
    max_pedestrians = 0
    any_grid = False
    sampled = 0
    peak_per_direction = {d: 0 for d in DIRECTIONS}
    frame_w = frame_h = 0

    try:
        _cancelled("during capture initialization")
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        native_fps = float(capture.get(cv2.CAP_PROP_FPS))
        if frame_count <= 0 or native_fps <= 0:
            raise ValueError("The video does not contain readable frames.")
        duration = frame_count / native_fps

        indices = _junction_sample_indices(frame_count, native_fps, sample_fps, max_frames)
        index_set = set(indices)
        last_index = indices[-1]
        interval = (indices[1] - indices[0]) / native_fps if len(indices) > 1 else 1.0
        max_disappeared = max(MAX_DISAPPEARED_FRAMES, int(math.ceil(MAX_DISAPPEARED_SECONDS / max(interval, 1e-3))))
        # One camera sees the whole junction: no approach-road geometry filters.
        tracker = CentroidIoUTracker(
            max_disappeared=max_disappeared,
            geometry=CameraGeometry(filters_enabled=False),
        )

        f_idx = 0
        while f_idx <= last_index:
            _cancelled("during frame sampling")
            if f_idx not in index_set:
                if not capture.grab():
                    break
                f_idx += 1
                continue

            ok, frame = capture.read()
            if not ok or frame is None:
                break
            validate_decoded_frame(frame, max_w=MAX_VIDEO_WIDTH, max_h=MAX_VIDEO_HEIGHT)
            frame_h, frame_w = frame.shape[:2]

            accepted, pedestrians, is_grid = _detection._detect_candidates(
                frame,
                model=model,
                cancellation_check=cancellation_check,
                imgsz=VIDEO_INFERENCE_IMGSZ,
            )
            sampled += 1
            any_grid = any_grid or is_grid
            max_pedestrians = max(max_pedestrians, pedestrians)

            per_dir = {d: 0 for d in DIRECTIONS}
            for det in accepted:
                per_dir[det["direction"]] += 1
            for d in DIRECTIONS:
                peak_per_direction[d] = max(peak_per_direction[d], per_dir[d])

            tracker.update(accepted, f_idx / native_fps, (frame_h, frame_w))

            # Keep the busiest frame (ties: the earliest) as the visual summary
            if representative_frame is None or len(accepted) > len(rep_detections):
                representative_frame = frame.copy()
                rep_detections = accepted
            del frame
            f_idx += 1
    finally:
        capture.release()

    if sampled == 0 or representative_frame is None or tracker is None:
        raise ValueError("Could not read any frames from the video.")

    _cancelled("before counting tracked vehicles")

    # Unique vehicles per approach. A track is confirmed if it was seen in at least two
    # samples or with good confidence; single low-confidence sightings are noise.
    counts = {d: 0 for d in DIRECTIONS}
    confirmed = 0
    for tr in tracker.all_tracks():
        if sampled > 1 and tr.hits < 2 and tr.confidence < 0.45:
            continue
        direction = tr.direction if tr.direction in counts else None
        if direction is None:
            continue
        counts[direction] += 1
        confirmed += 1
    counts = {d: min(MAX_VEHICLE_COUNT, c) for d, c in counts.items()}

    # Never report fewer vehicles than were visible at the same moment.
    for d in DIRECTIONS:
        counts[d] = max(counts[d], peak_per_direction[d])
    total = sum(counts.values())

    _cancelled("before writing annotated image")
    annotated_filename = f"{video_path.stem}-annotated.jpg"
    annotated_path = output_dir / annotated_filename
    _detection._write_annotated_frame(representative_frame, rep_detections, annotated_path)

    if cancellation_check and cancellation_check():
        try:
            annotated_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise OperationCancelledError("Video analysis was cancelled before returning result.")

    mode_text = "4-camera CCTV approach analysis" if any_grid else "aerial / perspective intersection analysis"
    if total:
        note = (
            f"Video analysed across its full length: {sampled} frames sampled over {duration:.1f}s, "
            f"vehicles tracked between frames and counted once per approach. "
            f"Local {_detection._model_label()} detection optimized for {mode_text}."
        )
    else:
        note = (
            f"No supported vehicles were detected in {sampled} frames sampled across the video. "
            f"Local {_detection._model_label()} detection optimized for {mode_text}."
        )
    if max_pedestrians:
        note += f" Pedestrians excluded (up to {max_pedestrians} per frame)."

    return {
        "counts": counts,
        "total_count": total,
        "detections": rep_detections,
        "pedestrians_excluded": max_pedestrians,
        "annotated_filename": annotated_filename,
        "analysis_note": note,
        "video_metrics": {
            "sampled_frames": sampled,
            "duration_seconds": round(duration, 1),
            "tracked_vehicles": confirmed,
            "peak_visible_per_direction": peak_per_direction,
        },
    }
