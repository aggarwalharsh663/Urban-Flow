# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Pictures of the junction cameras: reading, judging and counting. Used by the web server and the desktop worker."""

from __future__ import annotations

import json
import time
from typing import Annotated, BinaryIO, Optional

from pydantic import BaseModel, Field

from security_config import GLOBAL_INFERENCE_MANAGER, OperationCancelledError, verify_magic_bytes
from services.camera_health import split_by_zone

MAX_CAMERA_PICTURE_BYTES = 8 * 1024 * 1024


class PictureError(ValueError):
    """The text is for the user. `status` is the HTTP status of the web version."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class CameraZoneInput(BaseModel):
    points: Optional[list[tuple[Annotated[float, Field(ge=0, le=1)], Annotated[float, Field(ge=0, le=1)]]]] = Field(
        default=None, min_length=3, max_length=32
    )


class CameraCheckInput(BaseModel):
    session: str = Field(pattern=r"^[\w-]{1,40}$")
    camera: str = Field(pattern=r"^J\d{1,6}:[0-7]$")
    frame_time: Optional[float] = None


def parse_zone(text: str) -> list[list[float]]:
    try:
        points = json.loads(text)
        zone = [[float(x), float(y)] for x, y in points]
    except (ValueError, TypeError) as error:
        raise PictureError(422, "The counting area must be a list of [x, y] points.") from error
    if not 3 <= len(zone) <= 32 or not all(-2 <= v <= 3 for p in zone for v in p):
        raise PictureError(422, "The counting area needs 3 to 32 points inside the picture.")
    return zone


def read_picture(file: BinaryIO):
    import cv2
    import numpy as np

    raw = file.read(MAX_CAMERA_PICTURE_BYTES + 1)
    if len(raw) > MAX_CAMERA_PICTURE_BYTES:
        raise PictureError(413, "The camera picture is larger than 8 MB.")
    if not any(verify_magic_bytes(raw[:32], suffix) for suffix in (".jpg", ".png")):
        raise PictureError(400, "The camera picture must be a JPG or PNG file.")
    frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if frame is None or min(frame.shape[:2]) < 32 or max(frame.shape[:2]) > 4096:
        raise PictureError(400, "The camera picture could not be read.")
    return frame


def count_in_zone(frame, zone: list[list[float]], seconds: float) -> dict:
    """Vehicles waiting in the counting area of one camera picture."""
    from services import detection

    if not GLOBAL_INFERENCE_MANAGER.acquire(timeout=2.0):
        raise PictureError(429, "Inference capacity exhausted. Please retry in a few moments.")
    try:
        end = time.monotonic() + seconds  # the model may be busy or hang (UF-13)
        found, _, _ = detection._detect_candidates(frame, junction_camera=True, cancellation_check=lambda: time.monotonic() > end)
    except OperationCancelledError as error:
        raise PictureError(504, "Counting this picture timed out. Please try again.") from error
    except detection.ModelUnavailableError as error:
        raise PictureError(503, "Local YOLO model is unavailable. Check model files.") from error
    finally:
        GLOBAL_INFERENCE_MANAGER.release()
    height, width = frame.shape[:2]
    inside, outside = split_by_zone(found, zone, width, height)

    def boxes(items):
        return [{"class": d["class"], "box": [round(v / s, 4) for v, s in zip(d["box"], (width, height, width, height))]} for d in items]

    return {"count": len(inside), "ignored": len(outside), "counted_boxes": boxes(inside), "ignored_boxes": boxes(outside)}
