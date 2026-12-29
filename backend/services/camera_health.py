# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Is a junction camera good enough to be trusted, and which vehicles does it count?

A camera is trusted only while its pictures arrive, change and are clear. When it is not, its
junction must run on fixed timings (see services.vit_controller) until the camera has been good
again for several checks in a row.
"""

from __future__ import annotations

import threading
import time

import cv2
import numpy as np

try:
    from services.stop_line import box_contact_point, point_in_zone, zone_from_fractions
except ImportError:
    from backend.services.stop_line import box_contact_point, point_in_zone, zone_from_fractions

FAULTS = {
    "offline": "no picture arriving",
    "frozen": "picture is frozen",
    "blocked": "view is blocked",
    "dark": "picture is too dark",
    "blurred": "picture is too blurred",
}
BAD_CHECKS = 2   # one bad picture is not a fault
MAX_SESSIONS = 8  # open browser tabs to remember
GOOD_CHECKS = 3  # a camera has to prove itself before it is trusted again

# Measured on 1280 px junction pictures: below this sharpness the model finds about 3 of 4 vehicles
# or fewer. Rain, fog and night pictures that it can still count stay above these limits.
MIN_SHARPNESS = 9.0
MIN_BRIGHT = 6.0     # brightness of the brightest 2% of the picture
MIN_CONTRAST = 3.0
COVERED_CONTRAST = 8.0  # smooth and nearly even at the same time: something covers the lens


def assess_frame(frame: np.ndarray) -> dict:
    """Judge one picture: status is "ok" or one of FAULTS."""
    height, width = frame.shape[:2]
    small = cv2.resize(frame, (480, max(2, round(480 * height / width))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    contrast = float(gray.std())
    bright = float(np.percentile(gray, 98))
    edges = cv2.magnitude(cv2.Sobel(gray, cv2.CV_32F, 1, 0, scale=0.25), cv2.Sobel(gray, cv2.CV_32F, 0, 1, scale=0.25))
    sharpness = float(np.percentile(edges, 99)) / max(contrast, 1.0) * 10
    status = "ok"
    if bright < MIN_BRIGHT:
        status = "dark"
    elif contrast < MIN_CONTRAST or (contrast < COVERED_CONTRAST and sharpness < MIN_SHARPNESS):
        status = "blocked"
    elif sharpness < MIN_SHARPNESS:
        status = "blurred"
    return {"status": status, "contrast": round(contrast, 1), "bright": round(bright, 1), "sharpness": round(sharpness, 2)}


class CameraMonitor:
    """Remembers every camera. One bad picture never changes a light, and one good one never ends a fault."""

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, dict]] = {}

    def _open(self, session: str) -> dict[str, dict]:
        """The cameras of one open simulation. A reloaded simulation is a new session and starts clean."""
        cameras = self._sessions.pop(session, {})
        self._sessions[session] = cameras  # newest last
        while len(self._sessions) > MAX_SESSIONS:
            self._sessions.pop(next(iter(self._sessions)))
        return cameras

    def record(self, session: str, camera: str, status: str, frame_time: float | None = None) -> dict:
        with self._lock:
            cam = self._open(session).setdefault(camera, {"fault": None, "bad": 0, "good": 0, "checks": 0, "frame_time": None, "since": time.time()})
            if status == "ok" and frame_time is not None:
                if frame_time == cam["frame_time"]:
                    status = "frozen"
                cam["frame_time"] = frame_time
            cam["checks"] += 1
            cam["last"] = status
            if status == "ok":
                cam["good"] += 1
                cam["bad"] = 0
                if cam["fault"] and cam["good"] >= GOOD_CHECKS:
                    cam["fault"], cam["since"] = None, time.time()
            else:
                cam["bad"] += 1
                cam["good"] = 0
                if cam["bad"] >= BAD_CHECKS and cam["fault"] != status:
                    cam["fault"], cam["since"] = status, time.time()
            return self._view(camera, cam)

    @staticmethod
    def _view(camera: str, cam: dict) -> dict:
        return {
            "camera": camera,
            "fault": cam["fault"],
            "problem": FAULTS.get(cam["fault"]),
            "last_check": cam["last"],
            "checks": cam["checks"],
            "seconds": round(time.time() - cam["since"]),
        }

    def snapshot(self, session: str) -> list[dict]:
        with self._lock:
            return [self._view(k, c) for k, c in self._open(session).items()]


def split_by_zone(detections: list[dict], zone_fractions, width: int, height: int) -> tuple[list[dict], list[dict]]:
    """Vehicles standing inside the counting area, and all the others.

    A vehicle belongs to the area when the point where it touches the road is inside it, so parked
    vehicles, the footpath, the opposite side and the other roads are left out.
    """
    zone = zone_from_fractions(zone_fractions, width, height)
    inside, outside = [], []
    for det in detections:
        (inside if point_in_zone(zone, *box_contact_point(det["box"])) else outside).append(det)
    return inside, outside


CAMERA_MONITOR = CameraMonitor()
