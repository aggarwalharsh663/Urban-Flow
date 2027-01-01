# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Centralized Security Configuration and Enforcement for Urban Flow.
Defines security constants, authentication, rate limiting, file validation,
storage cleanup, model integrity, and atomic persistence.
"""
from __future__ import annotations

import base64
import contextlib
import functools
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

# backend/.env first: the settings below are read when this file is imported (UF-25)
try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

try:
    import fcntl  # not on Windows
except ImportError:
    fcntl = None

from PIL import Image

# Setup security logger
logger = logging.getLogger("urban_flow.security")


class OperationCancelledError(RuntimeError):
    """Raised when an operation is cooperatively cancelled before or during execution."""
    pass


class InvalidMediaError(ValueError):
    """
    A problem with the user's picture or video. The message is written for the user and may be shown.
    Any other ValueError is an internal error, and its text must not leave the server (UF-03).
    """

# Base directory references
BASE_DIR = Path(__file__).resolve().parent


def get_writable_data_dir() -> Path:
    """
    Return a writable data directory for runtime artifacts (tokens, uploads, reports, rate limits).
    Supports execution from C:\\Program Files (trusted by AppLocker / Software Restriction Policies).
    Prioritizes:
      1. Explicit URBAN_FLOW_DATA_DIR environment variable
      2. Local BASE_DIR (if writable, e.g. portable / dev / test mode)
      3. Fallback to %LOCALAPPDATA%\\Urban Flow (if BASE_DIR is read-only, e.g. Program Files under AppLocker)
    """
    custom = os.getenv("URBAN_FLOW_DATA_DIR", "").strip()
    if custom:
        p = Path(custom).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    try:
        test_file = BASE_DIR / ".write_test"
        test_file.touch(exist_ok=True)
        test_file.unlink(missing_ok=True)
        return BASE_DIR
    except (PermissionError, OSError):
        appdata = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA") or os.path.expanduser("~")
        fallback = Path(appdata) / "Urban Flow" / "data"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


DATA_DIR = get_writable_data_dir()
TOKEN_FILE = DATA_DIR / ".urban_flow_token"


def resolve_data_dir() -> Path:
    """
    Return the current effective writable data directory.
    Prioritizes URBAN_FLOW_DATA_DIR environment variable, followed by module-level DATA_DIR,
    falling back to get_writable_data_dir().
    """
    custom = os.getenv("URBAN_FLOW_DATA_DIR", "").strip()
    if custom:
        p = Path(custom).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p
    return DATA_DIR

# --- Security Constants ---
MAX_UPLOAD_SIZE_BYTES = 100 * 1024 * 1024  # 100 MB standard upload size (photos)
MAX_VIDEO_UPLOAD_SIZE_BYTES = 150 * 1024 * 1024  # 150 MB video upload size limit (Option B)
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi"}
ALLOWED_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | ALLOWED_VIDEO_EXTENSIONS

# Image & Video Processing Limits (Anti-Decompression-Bomb & Resource Bounding)
MAX_IMAGE_WIDTH = 4096
MAX_IMAGE_HEIGHT = 4096
MAX_IMAGE_PIXELS = 16_777_216  # 16 Megapixels
MAX_VIDEO_DURATION_SECONDS = 120.0
MAX_VIDEO_FRAMES = 7200
MAX_VIDEO_WIDTH = 3840
MAX_VIDEO_HEIGHT = 2160

# Input Limits
MAX_JUNCTION_NAME_LENGTH = 100
MAX_VEHICLE_COUNT = 10_000

# Concurrency & Timeouts
MAX_CONCURRENT_INFERENCES = 2
INFERENCE_TIMEOUT_SECONDS_IMAGE = 45
INFERENCE_TIMEOUT_SECONDS_VIDEO = 300  # whole-clip tracking (was 90 s for a single frame)
INFERENCE_TIMEOUT_SECONDS_MULTI_VIDEO = 580  # up to four clips; the web page gives up after 600 s
# These are defaults. services/analysis_jobs.py lists the environment settings that change them.

# Storage Retention & Cleanup
UPLOAD_RETENTION_HOURS = 24
REPORT_RETENTION_HOURS = 72
MAX_STORAGE_BYTES = 500 * 1024 * 1024  # 500 MB max total uploads & reports
MAX_REPORTS_COUNT = 500
PARTIAL_FILE_SECONDS = 15 * 60  # an unfinished file that nobody has written to for so long was left by a crash

# Verified SHA-256 Hashes for Supported YOLO Models
KNOWN_MODEL_HASHES = {
    "urbanflow_stage1_v8s.pt": "b246b31a972b749c9d3c28b27b942e2b1c9e7a0aca3e4df3b038656e6c39028b",  # Verified Stage 1 YOLOv8s Baseline A
    "urbanflow_yolov8s_e_best.pt": "f18e0ef89fe4a6d8d12caba2ce23fb6d0dcf2a9c541b13abce4d0d0093b3a2ee",  # Verified Stage 1 YOLOv8s Experiment E candidate
    "urbanflow_yolov8s_d_best.pt": "765874aa736b55b2d3587e99be53acaeab22883e1355bf97ea3985d812a7c128",  # Verified Stage 1 YOLOv8s Experiment D rollback
    "urbanflow_junction.pt": "ff8c6d1e4657804164d32be88c899688ac21bfb284cbb34341446b59808dd6f5",  # run-backend-simulation-model.bat
    "urbanflow_india.pt": "be31ebef85eccb123d95bcb519e3ae9b6e91df08a7071dc3d536179a273f9e66",
    "urbanflow_vit_weather.pt": "8c59b1ab80f8a4fe5542b9136614f653a2dd49c076ab2e0f417ec9d912f8943b",
    "urbanflow_vit_sim.pt": "f1c5116b4349f41f98c1000098223b0b87198eaa738da2d454563d4143aa3bf7",
    "yolov8n.pt": "f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36",
    "yolov8s.pt": "1f47a78bf100391c2a140b7ac73a1caae18c32779be7d310658112f7ac9aa78a",
    "yolov8m.pt": "5d4a90cdc7a21786cc59cd19778e9eafff836df9e2da32524737c7ee6efe4fe5",
}

# Protect Pillow against decompression bombs
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


# --- 1. API Authentication & Token Management with At-Rest Protection ---
_api_token_cache: Optional[str] = None
# Where the cached token came from: ("env", state of the blocked list) or (path, modification time) of the token file.
_api_token_source: Any = None
# Tokens saved without this mark come from versions that sent the master token to browsers (UF-01).
_TOKEN_FORMAT = "v2:"
_token_lock = threading.Lock()


def _dpapi_protect(plaintext: bytes) -> bytes:
    """Encrypt bytes using Windows DPAPI (CryptProtectData)."""
    if sys.platform != "win32":
        return plaintext
    try:
        import ctypes
        import ctypes.wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char)),
            ]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        in_blob = DATA_BLOB(
            len(plaintext),
            ctypes.cast(ctypes.create_string_buffer(plaintext), ctypes.POINTER(ctypes.c_char)),
        )
        out_blob = DATA_BLOB()
        if not crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            "UrbanFlowToken",
            None,
            None,
            None,
            0,
            ctypes.byref(out_blob),
        ):
            raise RuntimeError("CryptProtectData failed")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception as e:
        logger.warning("DPAPI protect failed: %s", e)
        return plaintext


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    """Decrypt bytes using Windows DPAPI (CryptUnprotectData)."""
    if sys.platform != "win32":
        return ciphertext
    try:
        import ctypes
        import ctypes.wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char)),
            ]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        in_blob = DATA_BLOB(
            len(ciphertext),
            ctypes.cast(ctypes.create_string_buffer(ciphertext), ctypes.POINTER(ctypes.c_char)),
        )
        out_blob = DATA_BLOB()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            0,
            ctypes.byref(out_blob),
        ):
            raise RuntimeError("CryptUnprotectData failed")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception as e:
        logger.warning("DPAPI unprotect failed: %s", e)
        return ciphertext


def secure_file_permissions(path: Path):
    """
    Apply strict file system ACLs/permissions to secure secrets at rest.
    On Windows, strips inherited permissions and grants exclusive access to current user.
    On POSIX, sets mode 0o600 for files or 0o700 for directories.
    """
    if not path.exists():
        return
    if sys.platform == "win32":
        try:
            username = os.environ.get("USERNAME") or os.environ.get("USER")
            if not username:
                try:
                    import getpass
                    username = getpass.getuser()
                except Exception:
                    username = None
            if username:
                perm = f"{username}:(OI)(CI)(F)" if path.is_dir() else f"{username}:(R,W)"
                subprocess.run(
                    ["icacls", str(path), "/inheritance:r", "/grant:r", perm, "/remove:g", "*S-1-5-18", "*S-1-5-32-544", "*S-1-3-4"],
                    capture_output=True,
                    check=False,
                )
        except Exception:
            pass
    elif hasattr(os, "chmod"):
        try:
            os.chmod(path, 0o700 if path.is_dir() else 0o600)
        except Exception:
            pass


def _stamp(path: Path) -> Any:
    try:
        return (str(path), path.stat().st_mtime_ns)
    except OSError:
        return None


def _token_file_stamp() -> Any:
    return _stamp(TOKEN_FILE)


def _retired_file() -> Path:
    """Hashes of tokens that must not be used again: URBAN_FLOW_API_TOKEN values and scoped tokens."""
    return TOKEN_FILE.with_name(".retired_api_tokens")


def _is_retired(token: str) -> bool:
    try:
        return hashlib.sha256(token.encode("utf-8")).hexdigest() in _retired_file().read_text(encoding="ascii").split()
    except FileNotFoundError:
        return False


def _retire(token: str) -> None:
    """Block a token for good. Only its hash is stored."""
    with _retired_file().open("a", encoding="ascii") as out:
        out.write(hashlib.sha256(token.encode("utf-8")).hexdigest() + "\n")
    secure_file_permissions(_retired_file())


def is_strong_token(token: str) -> bool:
    """A secret that somebody chose must be as hard to guess as a generated one (UF-14)."""
    return len(token) >= 32 and len(set(token)) >= 10


def _read_token_file() -> str:
    """A virus scanner or backup can hold the file for a moment. That is no reason to replace the token (UF-14)."""
    for _ in range(10):
        try:
            return TOKEN_FILE.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            raise
        except OSError:
            time.sleep(0.1)
    return TOKEN_FILE.read_text(encoding="utf-8").strip()


def _load_token_file() -> Optional[str]:
    """Read the saved token. Returns None if there is none, or if it may have been disclosed (UF-01)."""
    if not TOKEN_FILE.is_file():
        return None
    try:
        saved = _read_token_file()
        encrypted = saved.startswith("DPAPI:")
        body = saved[6:] if encrypted else saved
        if not body.startswith(_TOKEN_FORMAT):
            logger.warning(
                "The saved API token was made by a version that sent it to browsers. It is replaced now; "
                "scripts that use the old token need the new one."
            )
            return None
        body = body[len(_TOKEN_FORMAT):]
        token = _dpapi_unprotect(base64.b64decode(body)).decode("utf-8").strip() if encrypted else body
        return token if len(token) >= 32 else None
    except Exception as e:
        logger.warning("Could not read token file: %s", e)
        return None


def _create_token_file() -> str:
    """Generate and persist a new master token. Another process may win the race; then its token is used."""
    new_token = secrets.token_urlsafe(32)
    try:
        if sys.platform == "win32":
            enc = _dpapi_protect(new_token.encode("utf-8"))
            payload = "DPAPI:" + _TOKEN_FORMAT + base64.b64encode(enc).decode("ascii")
        else:
            payload = _TOKEN_FORMAT + new_token
        temp_file = TOKEN_FILE.with_name(f"{TOKEN_FILE.name}.{secrets.token_hex(4)}.tmp")
        try:
            temp_file.touch(mode=0o600)
            temp_file.write_text(payload, encoding="utf-8")
            secure_file_permissions(temp_file)
            os.replace(temp_file, TOKEN_FILE)
        finally:
            temp_file.unlink(missing_ok=True)
        secure_file_permissions(TOKEN_FILE)
        # Also secure .env if present
        env_file = BASE_DIR / ".env"
        if env_file.is_file():
            secure_file_permissions(env_file)
        return _load_token_file() or new_token
    except Exception as e:
        logger.warning("Could not persist generated API token: %s", e)
        return new_token


def get_or_create_api_token() -> str:
    """
    Retrieve or generate the master API token. It must never be sent to a browser: browsers get
    a session instead (see session_auth.py).
    Token is encrypted at rest using Windows DPAPI (or restricted file permissions on POSIX).
    Precedence:
      1. Environment variable URBAN_FLOW_API_TOKEN, if it is not easy to guess
      2. Stored DPAPI-encrypted token in TOKEN_FILE (.urban_flow_token)
      3. Newly generated 256-bit token persisted with DPAPI encryption and restricted permissions
    A token file that was replaced by another process (key rotation) takes effect without a restart.
    """
    global _api_token_cache, _api_token_source

    def cached() -> Optional[str]:
        if not _api_token_cache:
            return None
        if _api_token_source is None:
            return _api_token_cache
        if _api_token_source[0] == "env":
            return _api_token_cache if _api_token_source[1] == _stamp(_retired_file()) else None
        stamp = _token_file_stamp()
        return _api_token_cache if stamp is None or stamp == _api_token_source else None

    token = cached()
    if token:
        return token
    with _token_lock:
        token = cached()
        if token:
            return token
        env_token = os.getenv("URBAN_FLOW_API_TOKEN", "").strip()
        if env_token:
            retired_stamp = _stamp(_retired_file())
            if not is_strong_token(env_token):
                logger.error(
                    "URBAN_FLOW_API_TOKEN is ignored because it is easy to guess. Use at least 32 random characters, for "
                    "example from: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
                )
            elif _is_retired(env_token):
                logger.error("URBAN_FLOW_API_TOKEN is blocked because it leaked or was replaced. Remove it or set a new value.")
            else:
                _api_token_source, _api_token_cache = ("env", retired_stamp), env_token
                return env_token
        stamp = _token_file_stamp()
        token = _load_token_file()
        if token:
            secure_file_permissions(TOKEN_FILE)
        else:
            token = _create_token_file()
            stamp = _token_file_stamp()
        _api_token_source, _api_token_cache = stamp, token
        return token


def rotate_api_token() -> None:
    """
    Replace the master token. Scoped tokens, media tickets, launch codes and sessions made from it stop working.
    A token from URBAN_FLOW_API_TOKEN is blocked for good; until a new one is set, the token file is used.
    """
    global _api_token_cache, _api_token_source
    env_token = os.getenv("URBAN_FLOW_API_TOKEN", "").strip()
    with _token_lock:
        if env_token and not _is_retired(env_token):
            _retire(env_token)
        token = _create_token_file()
        _api_token_source, _api_token_cache = _token_file_stamp(), token


def retire_leaked_token(candidate: Optional[str]) -> bool:
    """Replace the master token if this value, found in a browser cookie, is the current one."""
    if not candidate or not safe_equals(candidate.strip(), get_or_create_api_token().strip()):
        return False
    logger.error("A browser presented the current master token in an old cookie. The token has leaked and is replaced.")
    rotate_api_token()
    return True


def safe_equals(a: Optional[str], b: Optional[str]) -> bool:
    """Constant-time string comparison that never raises on non-ASCII input.

    secrets.compare_digest raises TypeError for str arguments containing
    non-ASCII characters, which would turn a bad token into a server error
    instead of a clean rejection. Comparing UTF-8 bytes avoids that.
    """
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    return secrets.compare_digest(a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass"))


def verify_api_token(candidate: Optional[str]) -> bool:
    """Constant-time token verification to prevent timing attacks."""
    if not candidate:
        return False
    candidate = candidate.strip()
    expected = get_or_create_api_token().strip()
    if safe_equals(candidate, expected):
        return True
    # Also valid if it matches any active scoped token
    return bool(get_token_scopes(candidate))


# --- Scoped Authorization Model (R1) ---
SCOPE_READ = "read"
SCOPE_REPORTS_WRITE = "reports:write"
SCOPE_INFERENCE_WRITE = "inference:write"
SCOPE_ADMIN = "admin"
ALL_SCOPES = {SCOPE_READ, SCOPE_REPORTS_WRITE, SCOPE_INFERENCE_WRITE, SCOPE_ADMIN}


SCOPED_TOKEN_SECONDS = 24 * 3600
MAX_SCOPED_TOKEN_SECONDS = 90 * 24 * 3600


def _scoped_token_signature(body: str) -> str:
    import hmac
    key = hmac.new(get_or_create_api_token().strip().encode("utf-8"), b"urban-flow/scoped-token/v2", hashlib.sha256).digest()
    return hmac.new(key, body.encode("ascii"), hashlib.sha256).hexdigest()


def generate_scoped_token(scope: str, lifetime_seconds: int = SCOPED_TOKEN_SECONDS) -> str:
    """
    A token for a tool that needs only one scope: ufs2.<scope>.<expiry>.<random part>.<signature>
    Every token is different, ends by itself and can be revoked alone (UF-14). It is signed with a key derived from
    the master token, so replacing that ends all of them.
    """
    if scope not in ALL_SCOPES:
        raise ValueError(f"Invalid authorization scope: {scope}")
    if not 60 <= lifetime_seconds <= MAX_SCOPED_TOKEN_SECONDS:
        raise ValueError("A token can be valid for one minute to 90 days")
    body = f"ufs2.{scope}.{int(time.time() + lifetime_seconds)}.{secrets.token_urlsafe(16)}"
    return f"{body}.{_scoped_token_signature(body)}"


def _read_scoped_token(candidate: str) -> Optional[tuple[str, int]]:
    """(scope, expiry) of a genuine token, also if it is expired or revoked."""
    if len(candidate) > 256 or not candidate.isascii():
        return None
    parts = candidate.split(".")
    if len(parts) != 5 or parts[0] != "ufs2" or parts[1] not in ALL_SCOPES or not parts[2].isdigit() or len(parts[2]) > 12:
        return None
    if not safe_equals(parts[4], _scoped_token_signature(".".join(parts[:4]))):
        return None
    return parts[1], int(parts[2])


def revoke_scoped_token(token: str) -> bool:
    """End one scoped token now. Returns False if it is not a token of this installation."""
    token = token.strip()
    if _read_scoped_token(token) is None:
        return False
    if not _is_retired(token):
        _retire(token)
    return True


def get_token_scopes(candidate: Optional[str]) -> set[str]:
    """
    Return the set of authorization scopes granted to the candidate token.
    Master token inherently holds ALL_SCOPES.
    """
    if not candidate:
        return set()
    candidate = candidate.strip()
    master = get_or_create_api_token().strip()
    if safe_equals(candidate, master):
        return set(ALL_SCOPES)

    genuine = _read_scoped_token(candidate)
    if genuine is None or time.time() >= genuine[1]:
        return set()
    try:
        if _is_retired(candidate):
            return set()
    except OSError as exc:
        logger.error("The list of revoked tokens cannot be read, access denied: %s", exc)
        return set()
    return {genuine[0], SCOPE_READ}


def verify_token_scope(candidate: Optional[str], required_scope: str) -> bool:
    """Verify token validity and required scope in constant time."""
    if not candidate or not required_scope:
        return False
    scopes = get_token_scopes(candidate)
    return required_scope in scopes


# --- Media Preview Tickets (R2, R3) ---
def generate_media_ticket(filename: str, expires_in_seconds: int = 300) -> str:
    """
    Generate a short-lived HMAC media ticket for a specific file,
    eliminating raw master API token disclosure in URLs or browser history.
    """
    import hmac
    master = get_or_create_api_token().encode("utf-8")
    expiry = int(time.time()) + expires_in_seconds
    payload = f"{filename}:{expiry}"
    sig = hmac.new(master, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{expiry}_{sig}"


def verify_media_ticket(filename: str, ticket: Optional[str]) -> bool:
    """Verify short-lived media ticket in constant time."""
    if not ticket or "_" not in ticket:
        return False
    import hmac
    try:
        expiry_str, sig = ticket.split("_", 1)
        expiry = int(expiry_str)
        if time.time() > expiry:
            return False
        master = get_or_create_api_token().encode("utf-8")
        payload = f"{filename}:{expiry}"
        expected_sig = hmac.new(master, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        return safe_equals(sig, expected_sig)
    except Exception:
        return False


# --- 2. CORS & Origin Validation ---
DEFAULT_ALLOWED_ORIGINS = [
    "http://127.0.0.1:5174",
    "http://localhost:5174",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "app://urbanflow",
]


def get_allowed_origins() -> list[str]:
    """
    Return allowed origins.
    Wildcard ('*') is strictly disallowed.
    """
    configured = os.getenv("ALLOWED_ORIGINS", "").strip()
    if not configured:
        return list(DEFAULT_ALLOWED_ORIGINS)

    origins = []
    for item in configured.split(","):
        origin = item.strip()
        if not origin:
            continue
        if origin == "*":
            logger.error("Wildcard '*' in ALLOWED_ORIGINS is prohibited. Ignoring wildcard.")
            continue
        if not re.fullmatch(r"(https?|app)://[^/\s?#@]+", origin):  # also refuses "null" (UF-25)
            logger.error("'%s' in ALLOWED_ORIGINS is not an address like http://localhost:5174. Ignoring it.", origin)
            continue
        origins.append(origin)

    return origins if origins else list(DEFAULT_ALLOWED_ORIGINS)


# --- Host Header Validation (R5 Part B) ---
DEFAULT_ALLOWED_HOSTS = [
    "127.0.0.1:8000",
    "localhost:8000",
    "127.0.0.1:5174",
    "localhost:5174",
    "127.0.0.1",
    "localhost",
]


def get_allowed_hosts() -> set[str]:
    """Return explicit allowed Host headers for local server protection."""
    configured = os.getenv("ALLOWED_HOSTS", "").strip()
    if not configured:
        return set(DEFAULT_ALLOWED_HOSTS)
    hosts = set()
    for h in configured.split(","):
        clean = h.strip().lower()
        if clean:
            hosts.add(clean)
    return hosts or set(DEFAULT_ALLOWED_HOSTS)


# --- 3. Magic Bytes File Validation ---
MAGIC_BYTES = {
    ".jpg": [b"\xFF\xD8\xFF"],
    ".jpeg": [b"\xFF\xD8\xFF"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
}


def verify_magic_bytes(header: bytes, ext: str) -> bool:
    """Verify that file header bytes match the expected magic signature for the extension."""
    ext = ext.lower()
    if ext in MAGIC_BYTES:
        return any(header.startswith(sig) for sig in MAGIC_BYTES[ext])
    if ext == ".mp4":
        # MP4 ISO Base Media / QuickTime files have 'ftyp' at offset 4
        return len(header) >= 8 and header[4:8] == b"ftyp"
    if ext == ".avi":
        # RIFF AVI container: starts with 'RIFF' at 0..4 and 'AVI ' at 8..12
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"AVI "
    return False


def validate_image_file(path: Path) -> tuple[int, int]:
    """
    Validate that the image is legitimate, decodable, and within bounded dimensions.
    Returns (width, height) on success; raises InvalidMediaError on failure.
    """
    if not path.is_file():
        raise InvalidMediaError("Image file does not exist.")

    # Read header and verify magic bytes
    with path.open("rb") as f:
        header = f.read(32)
    ext = path.suffix.lower()
    if not verify_magic_bytes(header, ext):
        raise InvalidMediaError(f"File magic signature does not match extension '{ext}'. Fake or malformed file.")

    try:
        with Image.open(path) as img:
            img.verify()  # Verify integrity
        # Re-open to read dimensions after verify()
        with Image.open(path) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                raise InvalidMediaError("Image dimensions must be positive.")
            if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
                raise InvalidMediaError(
                    f"Image dimensions ({width}x{height}) exceed maximum allowed ({MAX_IMAGE_WIDTH}x{MAX_IMAGE_HEIGHT})."
                )
            if (width * height) > MAX_IMAGE_PIXELS:
                raise InvalidMediaError(
                    f"Image total pixels ({width * height}) exceed maximum allowed ({MAX_IMAGE_PIXELS})."
                )
            return width, height
    except InvalidMediaError as e:
        raise InvalidMediaError(f"Image validation failed: {e}") from e
    except Exception as e:  # the text of the image library can contain the path of the file
        raise InvalidMediaError("Image validation failed: the picture is damaged or not a supported format.") from e


def validate_video_file(path: Path) -> tuple[int, int, float, int]:
    """
    Validate that the video is decodable, has reasonable frame count, fps, and duration.
    Returns (width, height, fps, frame_count) on success; raises InvalidMediaError on failure.
    """
    import cv2

    if not path.is_file():
        raise InvalidMediaError("Video file does not exist.")

    with path.open("rb") as f:
        header = f.read(32)
    ext = path.suffix.lower()
    if not verify_magic_bytes(header, ext):
        raise InvalidMediaError(f"File magic signature does not match {ext.upper().lstrip('.')} video container. Fake or malformed file.")

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise InvalidMediaError("Could not open video file with OpenCV parser.")

    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        if width <= 0 or height <= 0:
            raise InvalidMediaError("Invalid video frame dimensions.")
        if width > MAX_VIDEO_WIDTH or height > MAX_VIDEO_HEIGHT:
            raise InvalidMediaError(
                f"Video dimensions ({width}x{height}) exceed maximum allowed ({MAX_VIDEO_WIDTH}x{MAX_VIDEO_HEIGHT})."
            )
        if fps <= 0 or fps > 120:
            raise InvalidMediaError(f"Invalid video frame rate: {fps} fps.")
        if frame_count <= 0:
            raise InvalidMediaError("Video contains no readable frames.")
        if frame_count > MAX_VIDEO_FRAMES:
            raise InvalidMediaError(
                f"Video frame count ({frame_count}) exceeds maximum allowed ({MAX_VIDEO_FRAMES} frames)."
            )

        duration = frame_count / fps
        if duration > MAX_VIDEO_DURATION_SECONDS:
            raise InvalidMediaError(
                f"Video duration ({duration:.1f}s) exceeds maximum allowed ({MAX_VIDEO_DURATION_SECONDS}s)."
            )

        # Check decodability of the middle frame
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_count // 2)
        ret, frame = cap.read()
        if not ret or frame is None:
            raise InvalidMediaError("Video frame decoding failed at representative frame.")

        return width, height, fps, frame_count
    finally:
        cap.release()


# --- 4. Model Integrity Verification (SEC-RES-01) ---
MAX_MODEL_BYTES = 1024**3  # the largest YOLOv8 model has 130 MB
CUSTOM_TRUSTED_MODEL_SHA256 = os.getenv("CUSTOM_TRUSTED_MODEL_SHA256", "").strip().lower()


@contextlib.contextmanager
def model_file_locked(model_path: Path):
    """
    On Windows nobody can change, replace or delete the model file in here, so the file that is loaded is the file
    whose checksum was compared (CM-4). Other systems have no such lock.
    """
    handle = None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        # GENERIC_READ, others may only read (FILE_SHARE_READ), OPEN_EXISTING
        handle = kernel32.CreateFileW(str(model_path), 0x80000000, 1, None, 3, 0, None)
        if handle == wintypes.HANDLE(-1).value:
            handle, code = None, ctypes.get_last_error()
            if code not in (2, 3):  # a missing file is reported by verify_model_integrity()
                raise OSError(code, "The model file is being changed by another program.")
    try:
        yield
    finally:
        if handle is not None:
            kernel32.CloseHandle(handle)


def verify_model_integrity(model_path: Path) -> bool:
    """
    Verify SHA-256 integrity hash of a YOLO model file.
    If the model filename is in KNOWN_MODEL_HASHES, ensures hash matches.
    Custom/unpinned models are blocked by default to prevent arbitrary code execution
    via PyTorch pickle deserialization, unless explicitly allowed via ALLOW_CUSTOM_UNPINNED_MODELS
    or matching CUSTOM_TRUSTED_MODEL_SHA256.
    """
    if not model_path.is_file():
        return False
    name = model_path.name.lower()
    if model_path.stat().st_size > MAX_MODEL_BYTES:
        logger.error("Model '%s' is larger than %s MB and was not opened.", name, MAX_MODEL_BYTES // 1024**2)
        return False

    h = hashlib.sha256()
    with model_path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    actual_hash = h.hexdigest().lower()

    expected_hash = KNOWN_MODEL_HASHES.get(name)
    if expected_hash:
        if actual_hash != expected_hash:
            logger.error(
                "Model integrity check FAILED for pinned model '%s'! Expected %s, got %s.",
                name,
                expected_hash,
                actual_hash,
            )
            return False
        return True

    # Custom / unpinned weights handling
    trusted_custom_hash = os.getenv("CUSTOM_TRUSTED_MODEL_SHA256", CUSTOM_TRUSTED_MODEL_SHA256).strip().lower()
    if trusted_custom_hash:
        if actual_hash == trusted_custom_hash:
            logger.info("Custom model '%s' matches CUSTOM_TRUSTED_MODEL_SHA256 (%s).", name, actual_hash)
            return True
        logger.error(
            "Custom model '%s' SHA-256 (%s) does not match CUSTOM_TRUSTED_MODEL_SHA256 (%s).",
            name,
            actual_hash,
            trusted_custom_hash,
        )
        return False

    allow_custom = os.getenv("ALLOW_CUSTOM_UNPINNED_MODELS", "").strip().lower() in ("true", "1")
    if not allow_custom:
        logger.error(
            "Security rejection: Model '%s' (SHA-256: %s) is unpinned. "
            "Loading unpinned PyTorch weights is prohibited by default to prevent deserialization vulnerabilities. "
            "Provide CUSTOM_TRUSTED_MODEL_SHA256 or set ALLOW_CUSTOM_UNPINNED_MODELS=true.",
            name,
            actual_hash,
        )
        return False

    logger.warning(
        "ALLOW_CUSTOM_UNPINNED_MODELS is enabled. Loading unpinned model '%s' (SHA-256: %s) with caution.",
        name,
        actual_hash,
    )
    return True


# --- 5. Rate Limiting (Token Bucket / Sliding Window & Process-Shared SQLite Backend - SEC-RES-04) ---
class SlidingWindowRateLimiter:
    """
    Thread-safe sliding-window rate limiter per client key (IP or session).
    """

    def __init__(self):
        self._history: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def is_allowed(self, client_key: str, max_requests: int, window_seconds: float) -> tuple[bool, int]:
        """
        Check if request is permitted.
        Returns (is_allowed, retry_after_seconds).
        """
        if not isinstance(client_key, str) or not client_key:
            client_key = "unknown"
        client_key = client_key[:128]

        now = time.time()
        window_start = now - window_seconds

        with self._lock:
            timestamps = self._history.get(client_key, [])
            # Prune timestamps older than window
            valid_timestamps = [t for t in timestamps if t > window_start]

            if len(valid_timestamps) >= max_requests:
                earliest = valid_timestamps[0]
                retry_after = max(1, int(window_seconds - (now - earliest)))
                self._history[client_key] = valid_timestamps
                return False, retry_after

            valid_timestamps.append(now)
            self._history[client_key] = valid_timestamps
            return True, 0

    def cleanup(self):
        """Prune stale client entries."""
        now = time.time()
        with self._lock:
            stale_keys = [k for k, v in self._history.items() if not v or (now - v[-1]) > 3600]
            for k in stale_keys:
                del self._history[k]


class ProcessSharedRateLimiter:
    """
    Multi-process-safe rate limiter backed by an embedded SQLite database in WAL mode (SEC-RES-04).
    Ensures consistent rate-limiting across multiple Uvicorn workers and processes.
    Falls back gracefully to in-memory sliding window if disk database is unavailable.
    """

    def __init__(self, db_path: Optional[Path] = None):
        self._fallback = SlidingWindowRateLimiter()
        self._use_fallback = False
        self._lock = threading.Lock()
        self.db_path = None
        try:
            if db_path:
                self.db_path = db_path
            else:
                base_data = resolve_data_dir()
                data_folder = base_data if base_data.name == "data" else (base_data / "data")
                self.db_path = data_folder / "rate_limits.sqlite3"
            self._init_db()
        except Exception as exc:
            logger.warning("Failed to initialize SQLite rate limiter: %s. Using in-memory fallback.", exc)
            self._use_fallback = True

    def _init_db(self):
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(str(self.db_path), timeout=5.0) as conn:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS rate_limits ("
                    "  key TEXT NOT NULL,"
                    "  timestamp REAL NOT NULL"
                    ");"
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_rate_key_time ON rate_limits(key, timestamp);")
            secure_file_permissions(self.db_path)
            for extra in (
                self.db_path.with_name(self.db_path.name + "-wal"),
                self.db_path.with_name(self.db_path.name + "-shm"),
            ):
                if extra.is_file():
                    secure_file_permissions(extra)
        except Exception as e:
            logger.warning("Could not initialize SQLite rate limiter (%s). Falling back to in-memory: %s", self.db_path, e)
            self._use_fallback = True

    def is_allowed(self, client_key: str, max_requests: int, window_seconds: float) -> tuple[bool, int]:
        if not isinstance(client_key, str) or not client_key:
            client_key = "unknown"
        client_key = client_key[:128]

        if self._use_fallback:
            return self._fallback.is_allowed(client_key, max_requests, window_seconds)

        now = time.time()
        window_start = now - window_seconds

        with self._lock:
            try:
                with sqlite3.connect(str(self.db_path), timeout=5.0) as conn:
                    with conn:
                        conn.execute("DELETE FROM rate_limits WHERE key = ? AND timestamp < ?", (client_key, window_start))
                        cursor = conn.execute(
                            "SELECT timestamp FROM rate_limits WHERE key = ? ORDER BY timestamp ASC",
                            (client_key,),
                        )
                        rows = cursor.fetchall()

                        if len(rows) >= max_requests:
                            earliest = rows[0][0]
                            retry_after = max(1, int(window_seconds - (now - earliest)))
                            return False, retry_after

                        conn.execute("INSERT INTO rate_limits (key, timestamp) VALUES (?, ?)", (client_key, now))
                        return True, 0
            except Exception as e:
                logger.debug("Database error in rate limiter: %s. Using memory fallback.", e)
                return self._fallback.is_allowed(client_key, max_requests, window_seconds)

    def reset(self):
        with self._lock:
            self._fallback._history.clear()
            if not self._use_fallback:
                try:
                    with sqlite3.connect(str(self.db_path), timeout=5.0) as conn:
                        with conn:
                            conn.execute("DELETE FROM rate_limits")
                except Exception:
                    pass

    @property
    def _history(self):
        class _HistoryProxy(dict):
            def __init__(proxy_self, parent):
                super().__init__()
                proxy_self._parent = parent

            def clear(proxy_self):
                proxy_self._parent.reset()
        return _HistoryProxy(self)

    def cleanup(self):
        if self._use_fallback:
            self._fallback.cleanup()
            return
        try:
            cutoff = time.time() - 3600
            with self._lock:
                with sqlite3.connect(str(self.db_path), timeout=5.0) as conn:
                    with conn:
                        conn.execute("DELETE FROM rate_limits WHERE timestamp < ?", (cutoff,))
        except Exception:
            pass


GLOBAL_RATE_LIMITER = ProcessSharedRateLimiter()


def _network(text: str):
    network = ipaddress.ip_network(text, strict=False)
    if network.prefixlen == 0:
        raise ValueError("this would trust every computer")
    return network


@functools.lru_cache(maxsize=8)
def _trusted_proxies(setting: str) -> tuple:
    """The networks of URBANFLOW_TRUSTED_PROXIES. One wrong entry makes the whole setting invalid: then no proxy is trusted."""
    try:
        return tuple(_network(part.strip()) for part in setting.split(",") if part.strip())
    except ValueError as exc:
        logger.error("URBANFLOW_TRUSTED_PROXIES is not valid (%s). No proxy is trusted.", exc)
        return ()


def _address(text: str):
    """IPv4 or IPv6 address, also written with a port. None if it is something else."""
    text = text.strip()
    if text.startswith("["):
        text = text[1:].partition("]")[0]
    elif text.count(":") == 1:
        text = text.partition(":")[0]
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def client_identity(peer: Optional[str], forwarded_for: Iterable[str] = ()) -> str:
    """
    Who is counted for a rate limit (UF-09). `peer` is the address of the connection, `forwarded_for` the values of
    X-Forwarded-For. Everybody can send that header, so it counts only if the connection comes from a proxy that is
    named in URBANFLOW_TRUSTED_PROXIES (addresses or networks, separated by commas). By default there is none.
    """
    if not peer:
        return "unknown"
    chain = [part for value in forwarded_for for part in value.split(",")]
    address = _address(peer)
    if chain and any(part.strip() == peer or (address and _address(part) == address) for part in chain):
        # A web server that trusts the header itself (uvicorn without --no-proxy-headers) has already replaced the
        # address of the connection by one from the header. The real one is lost, so all of these share one limit.
        return "forwarded-unverified"
    trusted = _trusted_proxies(os.getenv("URBANFLOW_TRUSTED_PROXIES", "").strip())

    def is_proxy(ip) -> bool:
        return any(ip.version == net.version and ip in net for net in trusted)

    if address and is_proxy(address):
        # Each proxy adds the address it saw at the end. The last one that is no proxy of ours is the client;
        # what stands before it was sent by the client and proves nothing.
        for part in reversed(chain):
            candidate = _address(part)
            if candidate is None:
                break
            address = candidate
            if not is_proxy(candidate):
                break
    if address is None:
        return peer[:64]
    if address.version == 6 and not address.is_loopback:
        # One customer gets a whole /64 network and could change its address for each request
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


# Default rate limits: (max_requests, window_seconds)
RATE_LIMIT_DEFAULTS = {
    "inference": (10, 60),    # 10 image/video analyses per minute
    "simulate": (30, 60),     # 30 simulations per minute
    "reports": (60, 60),      # 60 report operations per minute
    "general": (120, 60),     # 120 general requests per minute
    "session": (120, 60),     # is this browser signed in?
    "session_login": (10, 60),  # sign-in attempts
    "auth_failure": (30, 60),  # requests without valid credentials. Valid ones are never held up by this (UF-09)
    "camera_check": (300, 60),# picture health of the junction cameras
    "camera_count": (20, 60), # vehicle counts from a junction camera picture
    "vit_control": (240, 60), # live VIT campus signal control, one request covers every junction
}


# --- 6. Inference Concurrency Control ---
class InferenceConcurrencyManager:
    def __init__(self, max_concurrent: int = MAX_CONCURRENT_INFERENCES):
        self.resize(max_concurrent)

    def resize(self, max_concurrent: int):
        """Set the limit. Call it only at startup, while no permit is taken."""
        # Bounded: one release too many must not raise the limit
        self._semaphore = threading.BoundedSemaphore(max_concurrent)
        self._max = max_concurrent

    def acquire(self, timeout: float = 2.0) -> bool:
        return self._semaphore.acquire(timeout=timeout)

    def release(self):
        try:
            self._semaphore.release()
        except ValueError:
            pass


GLOBAL_INFERENCE_MANAGER = InferenceConcurrencyManager()


# --- 7. Atomic Report Persistence with Versioning & Audit History ---
_report_file_lock = threading.RLock()  # held by update_saved_report() while it reads, changes and writes


def read_report_atomic(report_path: Path, max_retries: int = 5, backoff: float = 0.05) -> dict:
    """
    Safely reads a report with concurrency lock coordination and retry mechanism
    to prevent transient Windows file-locking collisions during rapid concurrent updates.
    """
    with _report_file_lock:
        for attempt in range(max_retries):
            try:
                return json.loads(report_path.read_text(encoding="utf-8"))
            except (PermissionError, json.JSONDecodeError):
                if attempt == max_retries - 1:
                    raise
                time.sleep(backoff * (attempt + 1))


class DamagedReportError(ValueError):
    """The file of a saved report cannot be used any more."""


def open_report(report_path: Path) -> dict:
    """A saved report with everything that is needed to plan again, or DamagedReportError (UF-22)."""
    try:
        report = read_report_atomic(report_path)
        counts = report["counts"]
        usable = set(counts) == {"North", "South", "East", "West"} and all(type(n) is int and n >= 0 for n in counts.values())
        usable = usable and all(isinstance(report[key], str) for key in ("junction_name", "source", "analysed_at"))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.error("The report file '%s' is damaged: %s", report_path.name, type(exc).__name__)
        usable = False
    if not usable:
        raise DamagedReportError("This saved report is damaged. Please analyse the junction again.")
    return report


def sanitize_junction_name(name: Optional[str]) -> str:
    """Sanitize and length-limit junction name."""
    if not name:
        return "Demo Junction"
    cleaned = re.sub(r'[\x00-\x1f\\/:\*\?"<>\|]', "", name).strip()
    return cleaned[:MAX_JUNCTION_NAME_LENGTH] or "Demo Junction"


def save_report_atomic(report: dict, report_dir: Path, source_channel: str = "api") -> dict:
    """
    Atomically writes the report JSON to disk using a temporary file and rename.
    Maintains revision history, timestamp, and modification audit metadata.
    """
    report_dir.mkdir(parents=True, exist_ok=True)
    secure_file_permissions(report_dir)
    report_id = report.get("report_id")
    if not report_id or not str(report_id).isalnum():
        raise ValueError("Invalid or missing report_id.")

    target_path = report_dir / f"{report_id}.json"
    now_iso = datetime.now(timezone.utc).isoformat()

    with _report_file_lock:
        version = 1
        history: list[dict] = []

        if target_path.is_file():
            try:
                existing = json.loads(target_path.read_text(encoding="utf-8"))
                version = existing.get("version", 1) + 1
                history = existing.get("history", [])
                # Record the transition
                history.append({
                    "version": existing.get("version", 1),
                    "modified_at": now_iso,
                    "channel": source_channel,
                    "previous_counts": existing.get("counts"),
                    "previous_cycle": existing.get("cycle"),
                })
            except Exception as e:
                logger.warning("Could not read existing report for history tracking: %s", e)

        report["version"] = version
        report["last_modified_at"] = now_iso
        report["history"] = history[-20:]  # Keep latest 20 audit entries

        # Atomic write pattern: write to tmp file in same directory, flush, sync, replace
        temp_fd, temp_path = tempfile.mkstemp(dir=str(report_dir), prefix=f"tmp_{report_id}_", suffix=".json")
        try:
            with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            # On Windows, os.replace can encounter transient sharing locks under concurrent access
            for attempt in range(10):
                try:
                    os.replace(temp_path, target_path)
                    break
                except PermissionError:
                    if attempt == 9:
                        raise
                    time.sleep(0.05 * (attempt + 1))
        except Exception:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            raise
        if version == 1:
            _drop_oldest_reports(report_dir)

    return report


def _drop_oldest_reports(report_dir: Path) -> None:
    """Every new report counts, also those of simulations. The periodic cleanup alone would let them pile up (UF-11)."""
    reports = [p for p in report_dir.glob("*.json") if not p.name.startswith("tmp_")]
    if len(reports) <= MAX_REPORTS_COUNT:
        return

    for path in sorted(reports, key=file_time)[: len(reports) - MAX_REPORTS_COUNT]:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.debug("Could not delete report %s: %s", path, exc)


def file_time(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:  # just deleted by another job or program
        return 0.0


def result_cache_dir() -> Path:
    """Results and pictures of analysed videos, so that the same video is not analysed twice."""
    custom = os.getenv("URBANFLOW_RESULT_CACHE_DIR", "").strip()
    return Path(custom) if custom else resolve_data_dir() / ".analysis_cache"


def is_real_folder(path: Path) -> bool:
    """A folder, and not a link or junction that leads to a folder somewhere else (UF-12)."""
    if not path.is_dir() or path.is_symlink():
        return False
    if hasattr(os.path, "isjunction"):
        return not os.path.isjunction(path)
    # Python 3.10 and 3.11
    return getattr(os.lstat(path), "st_reparse_tag", 0) != getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def cached_results() -> list[Path]:
    """Only files with the name of a cache entry, because the folder can be any folder of the user."""
    folder = result_cache_dir()
    if not is_real_folder(folder):
        return []
    return [p for p in folder.iterdir() if re.fullmatch(r"[0-9a-f]{40}\.(json|jpg)", p.name) and p.is_file()]


# --- 8. Storage Accounting, Retention & Quota Enforcement (R4) ---
def _is_safe_path(base_dir: Path, target: Path) -> bool:
    try:
        resolved = target.resolve()
        return resolved.is_relative_to(base_dir.resolve())
    except Exception:
        return False


def get_default_tracked_dirs(
    upload_dir: Optional[Path] = None,
    report_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> list[Path]:
    """
    Return the list of directories to include in storage quota accounting.
    Includes upload directory, report directory, and resolved data directories.
    Avoids duplicate directories to prevent double counting.
    """
    base_data = resolve_data_dir()
    up = upload_dir or (base_data / "uploads")
    rep = report_dir or (base_data / "reports")

    # Resolve effective data directory:
    # 1. Explicit data_dir argument if provided
    # 2. If upload_dir was custom and has a sibling data/ directory, include it
    # 3. base_data / "data" by default
    if data_dir is not None:
        dt = data_dir
    elif upload_dir is not None and (upload_dir.parent / "data").is_dir() and upload_dir.parent != base_data:
        dt = upload_dir.parent / "data"
    else:
        dt = base_data if base_data.name == "data" else (base_data / "data")

    dirs: list[Path] = [up, rep, dt]

    # Also include base_data if it is distinct from up, rep, dt and exists
    # (e.g. SQLite DBs or caches stored directly in %LOCALAPPDATA%\Urban Flow\data)
    seen: set[Path] = set()
    for d in (up, rep, dt):
        try:
            seen.add(d.resolve())
        except Exception:
            seen.add(d)

    try:
        base_resolved = base_data.resolve()
        code_resolved = BASE_DIR.resolve()
    except Exception:
        base_resolved = base_data
        code_resolved = BASE_DIR

    # Only include base_data root if it is redirected (not the source code root BASE_DIR)
    # and distinct from up, rep, dt
    if base_resolved != code_resolved and base_resolved not in seen and base_data.is_dir():
        dirs.append(base_data)

    return dirs


def calculate_storage_usage(dirs: Optional[list[Path]] = None) -> int:
    """
    Calculate actual file sizes in managed storage directories.
    Avoids counting directories, ignores external symlinks, and safely handles missing paths.
    Deduplicates directories and physical files to prevent double counting.
    """
    if dirs is None:
        dirs = get_default_tracked_dirs()

    total = 0
    seen_dirs: set[Path] = set()
    seen_files: set[Path] = set()

    for d in dirs:
        if not d.is_dir():
            continue
        try:
            canonical_dir = d.resolve()
        except Exception:
            canonical_dir = d
        if canonical_dir in seen_dirs:
            continue
        seen_dirs.add(canonical_dir)

        try:
            for item in d.glob("*"):
                if not item.is_file() or item.name == ".gitkeep":
                    continue
                if item.is_symlink() and not _is_safe_path(d, item):
                    continue
                try:
                    canonical_item = item.resolve()
                    if canonical_item in seen_files:
                        continue
                    seen_files.add(canonical_item)
                    total += item.stat().st_size
                except (OSError, FileNotFoundError):
                    pass
        except Exception as e:
            logger.debug("Error calculating storage in %s: %s", d, e)
    return total


def _cache_usage() -> int:
    total = 0
    for item in cached_results():
        try:
            total += item.stat().st_size
        except OSError:  # just deleted
            pass
    return total


class StorageManager:
    """
    Manages disk space accounting, concurrent reservations, and enforcement
    of the 500 MB application storage cap (R4).
    """

    def __init__(
        self,
        upload_dir: Optional[Path] = None,
        report_dir: Optional[Path] = None,
        max_bytes: int = MAX_STORAGE_BYTES,
        *,
        data_dir: Optional[Path] = None,
    ):
        self._custom_upload_dir = upload_dir
        self._custom_report_dir = report_dir
        self._custom_data_dir = data_dir
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._reservations: dict[str, int] = {}
        self._active_files: set[str] = set()
        self._held: dict[str, Any] = {}

    @property
    def upload_dir(self) -> Path:
        return self._custom_upload_dir or (resolve_data_dir() / "uploads")

    @upload_dir.setter
    def upload_dir(self, value: Optional[Path]):
        self._custom_upload_dir = value

    @property
    def report_dir(self) -> Path:
        return self._custom_report_dir or (resolve_data_dir() / "reports")

    @report_dir.setter
    def report_dir(self, value: Optional[Path]):
        self._custom_report_dir = value

    @property
    def data_dir(self) -> Path:
        return self._custom_data_dir or (resolve_data_dir() / "data")

    @data_dir.setter
    def data_dir(self, value: Optional[Path]):
        self._custom_data_dir = value

    def get_tracked_dirs(self) -> list[Path]:
        return get_default_tracked_dirs(self.upload_dir, self.report_dir, self._custom_data_dir)

    def calculate_usage(self) -> int:
        return calculate_storage_usage(self.get_tracked_dirs()) + _cache_usage()

    def get_status(self) -> dict:
        used = self.calculate_usage()
        with self._lock:
            reserved = sum(self._reservations.values())
        effective_used = min(self.max_bytes, used + reserved)
        available = max(0, self.max_bytes - effective_used)
        pct = round((used / self.max_bytes) * 100, 2) if self.max_bytes > 0 else 0.0

        uploads_count = 0
        if self.upload_dir.is_dir():
            uploads_count = sum(1 for p in self.upload_dir.glob("*") if p.is_file() and p.name != ".gitkeep")
        reports_count = 0
        if self.report_dir.is_dir():
            reports_count = sum(1 for p in self.report_dir.glob("*.json") if p.is_file())

        return {
            "total_used_bytes": used,
            "reserved_bytes": reserved,
            "max_allowed_bytes": self.max_bytes,
            "available_bytes": available,
            "usage_percentage": pct,
            "uploads_count": uploads_count,
            "reports_count": reports_count,
        }

    def reserve(self, amount_bytes: int) -> tuple[bool, Optional[str]]:
        """
        Attempt to reserve storage capacity before accepting or writing files.
        If capacity is insufficient, triggers automated storage cleanup.
        Returns (is_allowed, reservation_id).
        """
        if amount_bytes <= 0:
            return True, None
        if amount_bytes > self.max_bytes:
            return False, None

        with self._lock:
            current_used = self.calculate_usage()
            current_reserved = sum(self._reservations.values())

            if (current_used + current_reserved + amount_bytes) > self.max_bytes:
                # Trigger cleanup to free space, accounting for current reservations
                cleanup_storage(
                    self.upload_dir,
                    self.report_dir,
                    target_free_bytes=current_reserved + amount_bytes,
                    active_files=self._active_files,
                    max_bytes=self.max_bytes,
                    data_dir=self._custom_data_dir,
                )
                current_used = self.calculate_usage()
                if (current_used + current_reserved + amount_bytes) > self.max_bytes:
                    logger.warning(
                        "Storage quota exceeded: requested %d bytes, current used %d, max %d",
                        amount_bytes, current_used, self.max_bytes,
                    )
                    return False, None

            res_id = secrets.token_hex(8)
            self._reservations[res_id] = amount_bytes
            return True, res_id

    def release(self, reservation_id: Optional[str]):
        if not reservation_id:
            return
        with self._lock:
            self._reservations.pop(reservation_id, None)

    def mark_active(self, filepath: Path):
        with self._lock:
            self._active_files.add(str(filepath.resolve()))

    def hold(self, filepath: Path):
        """
        Keep a complete file open until unmark_active(), so that the cleanup of another program that uses the same
        folder (web version and desktop app) does not delete it. Windows refuses to delete a file that is open here;
        elsewhere the lock says so. Both end with the process, also after a crash.
        """
        handle = filepath.open("rb")
        if fcntl:
            fcntl.flock(handle, fcntl.LOCK_SH)
        with self._lock:
            old = self._held.pop(str(filepath.resolve()), None)
            self._held[str(filepath.resolve())] = handle
        if old:
            old.close()

    def active_files(self) -> set[str]:
        with self._lock:
            return set(self._active_files)

    def unmark_active(self, filepath: Path):
        with self._lock:
            self._active_files.discard(str(filepath.resolve()))
            handle = self._held.pop(str(filepath.resolve()), None)
        if handle:
            handle.close()


def _is_held(path: Path) -> bool:
    """Is this file held open by a job, perhaps of another program? See StorageManager.hold()."""
    try:
        if fcntl:
            with path.open("rb") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            os.rename(path, path)  # changes nothing, but fails while the file is open elsewhere
        return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _deletable_uploads(upload_dir: Path, active: set[str]) -> list[Path]:
    """Uploads and pictures that belong to no running job. Pictures are named after their upload: <upload>-...jpg"""
    files = [p for p in upload_dir.glob("*") if p.is_file() and p.name != ".gitkeep"]
    busy = {Path(name).stem for name in active}
    busy |= {p.stem for p in files if "-" not in p.stem and p.stem not in busy and _is_held(p)}
    return [p for p in files if str(p.resolve()) not in active and p.stem not in busy and p.name.partition("-")[0] not in busy]


def _delete_partial_files(folder: Path, *patterns: str) -> int:
    """Files that were being written when the program ended. Complete files never have these names."""
    freed = 0
    for item in (p for pattern in patterns for p in folder.glob(pattern)):
        try:
            st = item.lstat()
            if st.st_mtime < time.time() - PARTIAL_FILE_SECONDS:
                item.unlink(missing_ok=True)
                freed += st.st_size
        except OSError as e:
            logger.debug("Could not delete partial file %s: %s", item, e)
    return freed


def cleanup_storage(
    upload_dir: Path,
    report_dir: Path,
    target_free_bytes: int = 0,
    active_files: Optional[set[str]] = None,
    max_bytes: int = MAX_STORAGE_BYTES,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Cleans up expired uploads and reports according to retention policies,
    and evicts oldest eligible non-expired files if needed to enforce the 500 MB storage cap.
    Guarantees active processing files are never deleted.
    """
    # Without a list, protect the files that running jobs have marked
    active = GLOBAL_STORAGE_MANAGER.active_files() if active_files is None else active_files
    now = time.time()
    upload_threshold = now - (UPLOAD_RETENTION_HOURS * 3600)
    report_threshold = now - (REPORT_RETENTION_HOURS * 3600)
    deleted_uploads = 0
    deleted_reports = 0
    freed_bytes = 0

    # Nothing outside the folders of the app may ever be deleted (UF-12)
    for folder in (upload_dir, report_dir, result_cache_dir()):
        if folder.is_dir() and not is_real_folder(folder):
            logger.error("%s is a link to another folder. It is not cleaned up.", folder)
    clean_uploads, clean_reports = is_real_folder(upload_dir), is_real_folder(report_dir)
    if clean_uploads:
        freed_bytes += _delete_partial_files(upload_dir, ".tmp_*", "staging_*.tmp")
    if clean_reports:
        freed_bytes += _delete_partial_files(report_dir, "tmp_*.json")
    if is_real_folder(result_cache_dir()):
        freed_bytes += _delete_partial_files(result_cache_dir(), "tmp_*.part")

    # 1. Clean expired uploads
    if clean_uploads:
        for item in _deletable_uploads(upload_dir, active):
            try:
                st = item.stat()
                if st.st_mtime < upload_threshold:
                    size = st.st_size
                    item.unlink(missing_ok=True)
                    deleted_uploads += 1
                    freed_bytes += size
            except Exception as e:
                logger.debug("Could not delete upload %s: %s", item, e)

    # 2. Clean expired reports
    if clean_reports:
        report_files = sorted(
            [p for p in report_dir.glob("*.json") if p.is_file() and str(p.resolve()) not in active],
            key=file_time,
        )
        for item in report_files:
            try:
                st = item.stat()
                if st.st_mtime < report_threshold:
                    size = st.st_size
                    item.unlink(missing_ok=True)
                    deleted_reports += 1
                    freed_bytes += size
            except Exception as e:
                logger.debug("Could not delete report %s: %s", item, e)

        # Enforce max report count
        remaining_reports = sorted(
            [p for p in report_dir.glob("*.json") if p.is_file() and str(p.resolve()) not in active],
            key=file_time,
        )
        if len(remaining_reports) > MAX_REPORTS_COUNT:
            excess = len(remaining_reports) - MAX_REPORTS_COUNT
            for item in remaining_reports[:excess]:
                try:
                    size = item.stat().st_size
                    item.unlink(missing_ok=True)
                    deleted_reports += 1
                    freed_bytes += size
                except Exception:
                    pass

    tracked_dirs = get_default_tracked_dirs(upload_dir, report_dir, data_dir)
    current_total = calculate_storage_usage(tracked_dirs) + _cache_usage()
    max_threshold = max_bytes - target_free_bytes

    # 3. Cached results contain pictures of the uploads, so they are kept no longer than those. If space is needed,
    # they go first: they only save time.
    for item in sorted(cached_results(), key=file_time):
        try:
            st = item.stat()
            if st.st_mtime < upload_threshold or current_total > max_threshold:
                item.unlink(missing_ok=True)
                freed_bytes += st.st_size
                current_total -= st.st_size
        except OSError as e:
            logger.debug("Could not delete cached result %s: %s", item, e)

    # 4. If storage still exceeds MAX_STORAGE_BYTES or target_free_bytes > 0:
    # Evict oldest uploads first
    if current_total > max_threshold and clean_uploads:
        candidate_uploads = sorted(
            _deletable_uploads(upload_dir, active),
            key=file_time,
        )
        for item in candidate_uploads:
            if current_total <= max_threshold:
                break
            try:
                size = item.stat().st_size
                item.unlink(missing_ok=True)
                deleted_uploads += 1
                freed_bytes += size
                current_total -= size
            except Exception:
                pass

    return {
        "deleted_uploads": deleted_uploads,
        "deleted_reports": deleted_reports,
        "freed_bytes": freed_bytes,
        "current_usage_bytes": calculate_storage_usage(tracked_dirs) + _cache_usage(),
    }


GLOBAL_STORAGE_MANAGER = StorageManager()
