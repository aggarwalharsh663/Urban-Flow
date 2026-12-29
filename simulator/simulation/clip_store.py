# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Storage for recorded clips (FH-1).

Clips live only in <data>/clips. The server chooses every folder and file name, so nothing in a request can
influence where data is written. Number, total size, age and free disk space are limited. A recording is
refused when a limit is reached; only recordings older than the retention time are ever removed.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger("urban_flow.simulator")

CLIP_NAME = re.compile(r"clip_\d{8}_\d{6}(_[0-9a-f]{8})?")
CLIP_FILES = frozenset({"north.mp4", "south.mp4", "east.mp4", "west.mp4"})
MB = 1024 * 1024


def _setting(name: str, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(os.getenv(name, "") or default)))
    except ValueError:
        logger.warning("Ignoring invalid %s", name)
        return default


class ClipError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def looks_like_video(data: bytes, kind: str) -> bool:
    return data[4:8] == b"ftyp" if kind == "mp4" else data[:4] == b"\x1aE\xdf\xa3"


class ClipStore:
    def __init__(self, data_dir: str) -> None:
        self.root = Path(data_dir).resolve() / "clips"
        self.max_bytes = _setting("URBANFLOW_SIM_CLIPS_MAX_MB", 1024, 10, 1024 * 1024) * MB
        self.max_clips = _setting("URBANFLOW_SIM_CLIPS_MAX_COUNT", 100, 1, 100_000)
        self.keep_days = _setting("URBANFLOW_SIM_CLIPS_KEEP_DAYS", 30, 0, 36_500)  # 0 = keep for ever
        self.min_free_bytes = 500 * MB
        self._lock = threading.Lock()

    # -- reading ------------------------------------------------------------
    def _folders(self) -> list[Path]:
        """Real clip folders only; links and anything the user put here are left alone."""
        if not self.root.is_dir():
            return []
        return [
            p for p in self.root.iterdir()
            if CLIP_NAME.fullmatch(p.name) and p.is_dir() and p.resolve() == p.absolute()
        ]

    @staticmethod
    def _size(folder: Path) -> int:
        return sum(f.stat().st_size for f in folder.iterdir() if f.is_file())

    def open_file(self, clip: str, name: str) -> Optional[Path]:
        if not CLIP_NAME.fullmatch(clip) or name not in CLIP_FILES:
            return None
        path = self.root / clip / name
        try:
            real = path.resolve(strict=True)
        except OSError:
            return None
        return real if real == path.absolute() and real.is_file() else None

    # -- writing ------------------------------------------------------------
    def _remove_expired(self) -> None:
        if not self.keep_days:
            return
        limit = time.time() - self.keep_days * 86400
        for folder in self._folders():
            if folder.stat().st_mtime < limit:
                shutil.rmtree(folder, ignore_errors=True)
                logger.info("Removed expired recording %s", folder.name)

    def _check_room(self, wanted: int) -> None:
        folders = self._folders()
        if len(folders) >= self.max_clips:
            raise ClipError(507, "storage_full", "The limit for saved recordings is reached. Delete old recordings first.")
        if sum(map(self._size, folders)) + wanted > self.max_bytes or shutil.disk_usage(self.root).free - wanted < self.min_free_bytes:
            raise ClipError(507, "storage_full", "There is not enough room for this recording. Delete old recordings first.")

    def save(self, videos: dict[str, bytes], kind: str, telemetry: list) -> tuple[str, list[str], list[str]]:
        """Store one recording completely or not at all. Returns (name, files, sides that can be downloaded)."""
        for side, data in videos.items():
            if not looks_like_video(data, kind):
                raise ClipError(400, "invalid_request", f"{side} is not a {kind} video")
        if not videos:
            raise ClipError(400, "invalid_request", "At least one video is required")
        notes = json.dumps(telemetry, indent=2).encode("utf-8")
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            for left in self.root.glob(".new_*"):  # after a crash; no other save runs while the lock is held
                shutil.rmtree(left, ignore_errors=True)
            self._remove_expired()
            self._check_room(sum(map(len, videos.values())) + len(notes))
            name = f"clip_{datetime.datetime.now():%Y%m%d_%H%M%S}_{secrets.token_hex(4)}"
            folder = self.root / f".new_{secrets.token_hex(8)}"
            folder.mkdir()
            try:
                files, ready = [], []
                for side, data in videos.items():
                    target = folder / f"{side}.{kind}"
                    target.write_bytes(data)
                    if kind == "webm" and self._to_mp4(target, folder / f"{side}.mp4"):
                        target.unlink()
                        target = folder / f"{side}.mp4"
                    files.append(target.name)
                    if target.suffix == ".mp4":
                        ready.append(side)
                (folder / "telemetry.json").write_bytes(notes)
                files.append("telemetry.json")
                self._check_room(self._size(folder))
                os.replace(folder, self.root / name)
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            return name, files, ready

    @staticmethod
    def _to_mp4(source: Path, target: Path) -> bool:
        tool = shutil.which("ffmpeg")
        if not tool:
            return False
        try:
            done = subprocess.run(
                [
                    tool, "-nostdin", "-y", "-protocol_whitelist", "file", "-f", "matroska", "-i", str(source),
                    "-t", "600", "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-profile:v", "high",
                    "-level:v", "4.1", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-fs", str(100 * MB), str(target),
                ],
                stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=600,
            )
            if done.returncode == 0 and target.is_file():
                return True
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Video conversion failed: %s", type(exc).__name__)
        target.unlink(missing_ok=True)
        return False
