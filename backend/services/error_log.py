# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Protected server-side error log (UF-03).

An HTTP answer carries a short general message and an error number. The full exception is written here under the
same number: <data folder>/logs/backend-errors.log, readable by the current user only, never served over HTTP.
"""
from __future__ import annotations

import logging
import logging.handlers
import re
import secrets
from pathlib import Path

try:
    from security_config import resolve_data_dir, secure_file_permissions
except ImportError:
    from backend.security_config import resolve_data_dir, secure_file_permissions

LOG_MAX_BYTES = 2 * 1024 * 1024  # 2 MB per file, 1 + 3 files kept
LOG_BACKUPS = 3
LOGGED_NAMES = ("urban_flow", "video_tracker")

_REDACTIONS = (
    (re.compile(r"(?i)\bbearer\s+\S+"), "Bearer [removed]"),
    (re.compile(r"://[^\s/@:]+:[^\s/@]+@"), "://[removed]@"),
    (
        re.compile(r"(?i)([\w-]*(?:token|password|passwd|secret|api[_-]?key|authorization|cookie)[\"']?\s*[=:]\s*)[\"']?[^\s\"',;]+"),
        r"\1[removed]",
    ),
    (re.compile(r"\b(?:uflc1|ufs2|ufsim2)\.\S+"), "[removed]"),  # launch codes, scoped tokens, simulator links
    # The API token and the session ids are random strings of 43 characters
    (re.compile(r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Z])(?=[\w-]*[a-z])[\w-]{40,}"), "[removed]"),
)


def redact(text: str) -> str:
    """Remove tokens, passwords and keys. Paths and messages stay: this log is for finding the cause."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def new_error_id() -> str:
    return secrets.token_hex(4)


def error_log_path() -> Path:
    return resolve_data_dir() / "logs" / "backend-errors.log"


def configure_error_log() -> Path | None:
    """Send warnings and errors of the backend to the protected file. Safe to call again."""
    path = error_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        secure_file_permissions(path.parent)
        handler = logging.handlers.RotatingFileHandler(
            path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8", delay=True
        )
    except OSError as exc:
        logging.getLogger("urban_flow.backend").warning("The error log file is not available: %s", exc)
        return None
    handler.setLevel(logging.WARNING)
    handler.setFormatter(_RedactingFormatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    handler.urban_flow_error_log = True
    for name in LOGGED_NAMES:
        log = logging.getLogger(name)
        for old in [h for h in log.handlers if getattr(h, "urban_flow_error_log", False)]:
            log.removeHandler(old)
            old.close()
        log.addHandler(handler)
    return path
