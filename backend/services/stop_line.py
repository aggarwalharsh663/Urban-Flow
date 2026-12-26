# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Stop-line (zebra crossing) detection and the approach counting zone.

For a camera that watches one signal approach, the vehicles that matter for the
signal plan are the ones waiting *behind* the zebra crossing on that approach.
Vehicles already past the crossing, on the far side of the junction, on the
cross street or on the opposite carriageway must not be counted.

The counting zone is resolved per camera in this order:

1. ``approach_zone`` polygon from camera_geometry.json (calibrated, most accurate)
2. the zebra crossing found automatically in the clip: everything below the
   near edge of the crossing
3. a fixed fallback line at ``stop_line_y`` of the frame height
"""

from __future__ import annotations

import logging
from typing import Optional, Sequence

import cv2
import numpy as np

LOGGER = logging.getLogger("urbanflow.stop_line")

# Small tolerance so a vehicle stopped exactly on the stop line still counts
STOP_LINE_TOLERANCE = 0.012


def _stripe_components(img: np.ndarray) -> np.ndarray:
    """Bright, unsaturated, compact blobs: candidate zebra stripes (cx, cy, x, y, w, h)."""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    value = hsv[..., 2]
    k = max(31, (int(0.125 * w) // 2) * 2 + 1)
    local = cv2.blur(value, (k, k)).astype(np.int16)
    mask = (((value.astype(np.int16) - local) > 18) & (hsv[..., 1] < 60) & (value > 110)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, _, stats, cents = cv2.connectedComponentsWithStats(mask)
    out = []
    min_side = max(4, int(round(5 * w / 960.0)))
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if y < 0.2 * h or y + bh > 0.95 * h:
            continue
        if area < 0.00005 * w * h or area > 0.003 * w * h or bw < min_side or bh < min_side:
            continue
        if area / float(bw * bh) < 0.33 or bw > 5 * bh or bh > 4 * bw:
            continue
        out.append((cents[i][0], cents[i][1], x, y, bw, bh))
    return np.array(out, dtype=float).reshape(-1, 6)


def _zebra_candidates(img: np.ndarray, iterations: int = 500, seed: int = 1) -> list[dict]:
    """RANSAC over stripe blobs: rows of >= 6 evenly spaced, equal-height stripes."""
    h, w = img.shape[:2]
    comps = _stripe_components(img)
    found: list[dict] = []
    if len(comps) < 6:
        return found
    rng = np.random.default_rng(seed)
    seen: set[tuple] = set()
    for _ in range(iterations):
        i, j = rng.choice(len(comps), 2, replace=False)
        if abs(comps[j, 0] - comps[i, 0]) < 5:
            continue
        slope = (comps[j, 1] - comps[i, 1]) / (comps[j, 0] - comps[i, 0])
        if abs(slope) > 0.3:
            continue
        dist = np.abs(comps[:, 1] - (comps[i, 1] + slope * (comps[:, 0] - comps[i, 0])))
        inliers = np.where(dist < 0.45 * np.maximum(comps[:, 5], 5))[0]
        key = tuple(inliers.tolist())
        if len(inliers) < 6 or key in seen:
            continue
        seen.add(key)
        rows = comps[inliers]
        rows = rows[np.argsort(rows[:, 0])]
        hm = np.median(rows[:, 5])
        rows = rows[np.abs(rows[:, 5] - hm) < 0.5 * hm]
        if len(rows) < 6:
            continue
        gaps = np.diff(rows[:, 0])
        base = float(np.percentile(gaps, 35))
        if base < 6:
            continue
        # Chain of stripes spaced ~1x, 2x or 3x apart (a vehicle may hide a stripe or two)
        chains, cur = [], [0]
        for k, gap in enumerate(gaps):
            ratio = gap / base
            m = round(ratio)
            if 1 <= m <= 3 and abs(ratio - m) < 0.3 * m:
                cur.append(k + 1)
            else:
                chains.append(cur)
                cur = [k + 1]
        chains.append(cur)
        chain = max(chains, key=len)
        if len(chain) < 6:
            continue
        rows = rows[chain]
        unit_gaps = int(np.sum(np.abs(np.diff(rows[:, 0]) / base - 1) < 0.3))
        if unit_gaps < 4 or base > 5 * np.median(rows[:, 4]) + 10:
            continue
        bottom = np.polyfit(rows[:, 0], rows[:, 3] + rows[:, 5], 1)
        found.append({
            "bottom": bottom,
            "stripe_height": float(np.median(rows[:, 5])),
            "x0": float(rows[:, 2].min()),
            "x1": float((rows[:, 2] + rows[:, 4]).max()),
            "y_mid": float(np.polyval(bottom, w / 2)) / h,
            "stripes": len(rows),
        })
    found.sort(key=lambda z: -z["stripes"] * z["stripe_height"])
    unique: list[dict] = []
    for z in found:
        if all(abs(z["y_mid"] - u["y_mid"]) > 0.03 for u in unique):
            unique.append(z)
    return unique


def detect_stop_line(frames: Sequence[np.ndarray], y_range: tuple[float, float] = (0.35, 0.85)) -> Optional[dict]:
    """
    Find the zebra crossing nearest the camera across several frames of one clip.
    Returns {"bottom": (slope, intercept), "x0", "x1", "support"} in pixel
    coordinates of the given frames, or None.
    """
    frames = [f for f in frames if f is not None and f.size]
    if not frames:
        return None
    # Work at a fixed 960 px width so the stripe-size thresholds behave the same for every camera
    src_w = frames[0].shape[1]
    scale = 960.0 / src_w
    if abs(scale - 1.0) > 1e-3:
        frames = [cv2.resize(f, (960, max(1, int(round(f.shape[0] * scale)))), interpolation=cv2.INTER_AREA) for f in frames]
    votes: list[dict] = []
    for img in frames:
        try:
            votes.extend(_zebra_candidates(img))
        except Exception as exc:  # detection must never break analysis
            LOGGER.debug("Zebra detection failed on a frame: %s", exc)
    if not votes:
        return None
    clusters: list[list[dict]] = []
    for z in sorted(votes, key=lambda item: item["y_mid"]):
        if clusters and abs(z["y_mid"] - float(np.median([c["y_mid"] for c in clusters[-1]]))) < 0.05:
            clusters[-1].append(z)
        else:
            clusters.append([z])
    # Far-side crossings near the horizon are ignored; the stop line sits in the lower part of the view.
    supported = [
        c for c in clusters
        if len(c) >= 2 and y_range[0] <= float(np.median([z["y_mid"] for z in c])) <= y_range[1]
    ]
    if not supported:
        return None
    # The stop-line crossing is the nearest one to the camera: it has the tallest stripes.
    best = max(supported, key=lambda c: (float(np.median([z["stripe_height"] for z in c])), len(c)))
    slope, intercept = (float(v) for v in np.median([z["bottom"] for z in best], axis=0))
    return {
        "bottom": (slope, intercept / scale),  # slope is scale-invariant; intercept back to source pixels
        "x0": float(np.median([z["x0"] for z in best])) / scale,
        "x1": float(np.median([z["x1"] for z in best])) / scale,
        "support": len(best),
    }


def zone_from_stop_line(
    slope: float,
    intercept: float,
    width: int,
    height: int,
    x_min: float = 0.0,
    x_max: Optional[float] = None,
    x_min_top: Optional[float] = None,
    x_max_top: Optional[float] = None,
) -> np.ndarray:
    """Everything below (nearer the camera than) the stop line within [x_min, x_max]."""
    tol = STOP_LINE_TOLERANCE * height
    left_x = float(np.clip(x_min, 0, max(0, width - 1)))
    right_x = float(np.clip(width if x_max is None else x_max, left_x + 1, width))
    # A road divider usually looks slanted, so its x at the stop line can differ from its x at the bottom
    top_left = left_x if x_min_top is None else float(np.clip(x_min_top, 0, max(0, width - 1)))
    top_right = right_x if x_max_top is None else float(np.clip(x_max_top, top_left + 1, width))
    y_left = float(np.clip(slope * top_left + intercept - tol, 0, height - 2))
    y_right = float(np.clip(slope * top_right + intercept - tol, 0, height - 2))
    return np.array([[top_left, y_left], [top_right, y_right], [right_x, height], [left_x, height]], dtype=np.float32)


def zone_from_fractions(points: Sequence[Sequence[float]], width: int, height: int) -> np.ndarray:
    return np.array([[float(x) * width, float(y) * height] for x, y in points], dtype=np.float32)


def point_in_zone(zone: Optional[np.ndarray], x: float, y: float) -> bool:
    if zone is None:
        return True
    return cv2.pointPolygonTest(zone.reshape(-1, 1, 2), (float(x), float(y)), False) >= 0


def box_contact_point(box: Sequence[float]) -> tuple[float, float]:
    """Where the vehicle touches the road: bottom-centre of its box."""
    x1, _, x2, y2 = box[:4]
    return (float(x1) + float(x2)) / 2.0, float(y2)


def _approach_x_bounds(geometry, width: int) -> tuple[float, float]:
    """Return horizontal bounds [x_min, x_max] covering only the monitored side of the road."""
    if not getattr(geometry, "filters_enabled", True):
        return 0.0, float(width)
    median_px = float(np.clip(float(getattr(geometry, "median_x", 0.60)), 0.1, 0.9)) * width
    side = str(getattr(geometry, "approach_side", "left")).strip().lower()
    if side == "right":
        return median_px, float(width)
    return 0.0, median_px


def _divider_top_bounds(geometry, width: int) -> dict:
    """Divider position where it meets the stop line (median_x_top), if configured."""
    top = getattr(geometry, "median_x_top", None)
    if top is None or not getattr(geometry, "filters_enabled", True):
        return {}
    top_px = float(np.clip(float(top), 0.1, 0.9)) * width
    side = str(getattr(geometry, "approach_side", "left")).strip().lower()
    return {"x_min_top": top_px} if side == "right" else {"x_max_top": top_px}


def side_divider(geometry, zone: np.ndarray, source: str) -> Optional[tuple]:
    """(top point, bottom point, side) of the zone edge along the road divider, or None."""
    if source == "configured" or not getattr(geometry, "filters_enabled", True):
        return None
    side = str(getattr(geometry, "approach_side", "left")).strip().lower()
    top, bottom = (zone[0], zone[3]) if side == "right" else (zone[1], zone[2])
    return (float(top[0]), float(top[1])), (float(bottom[0]), float(bottom[1])), side


def on_other_side(divider: Optional[tuple], x: float, y: float, margin: float) -> bool:
    """True for a road point behind the stop line but across the divider."""
    if divider is None:
        return False
    (x_top, y_top), (x_bottom, y_bottom), side = divider
    if y < y_top:  # past the stop line: turning vehicles may legitimately cross this line
        return False
    t = min(1.0, (y - y_top) / max(1.0, y_bottom - y_top))
    edge = x_top + t * (x_bottom - x_top)
    return x < edge - margin if side == "right" else x > edge + margin


def resolve_counting_zone(geometry, frames: Sequence[np.ndarray], width: int, height: int) -> tuple[np.ndarray, str]:
    """Return (zone polygon in pixels, source) where source is configured / auto-zebra / fallback."""
    configured = getattr(geometry, "approach_zone", None)
    if configured and len(configured) >= 3:
        return zone_from_fractions(configured, width, height), "configured"
    x_min, x_max = _approach_x_bounds(geometry, width)
    top_bounds = _divider_top_bounds(geometry, width)
    if getattr(geometry, "auto_detect_stop_line", True):
        found = detect_stop_line(frames)
        if found is not None:
            slope, intercept = found["bottom"]
            return zone_from_stop_line(slope, intercept, width, height, x_min=x_min, x_max=x_max, **top_bounds), "auto-zebra"
    y = float(getattr(geometry, "stop_line_y", 0.45)) * height
    return zone_from_stop_line(0.0, y, width, height, x_min=x_min, x_max=x_max, **top_bounds), "fallback"


def draw_counting_zone(img: np.ndarray, zone: np.ndarray, source: str) -> None:
    """Shade the counting zone and draw its edge so the operator can see what was counted."""
    pts = zone.reshape(-1, 1, 2).astype(np.int32)
    overlay = img.copy()
    cv2.fillPoly(overlay, [pts], (60, 170, 60))
    cv2.addWeighted(overlay, 0.18, img, 0.82, 0, dst=img)
    cv2.polylines(img, [pts], True, (40, 200, 255), 2, cv2.LINE_AA)
    top = zone[np.argsort(zone[:, 1])[:2]]
    label = f"COUNT ZONE: behind stop line ({source})"
    x = int(max(4, min(top[:, 0].min(), img.shape[1] - 330)))
    y = int(max(36, top[:, 1].min() - 8))
    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
    cv2.rectangle(img, (x - 3, y - th - 5), (x + tw + 4, y + 4), (20, 24, 33), -1)
    cv2.putText(img, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (40, 200, 255), 1, cv2.LINE_AA)
