# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager, nullcontext
from dataclasses import dataclass
import functools
import hashlib
import json
import logging
import os
import re
import signal
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Annotated, Any, Optional

from services.cpu_speed import use_full_cpu_speed

use_full_cpu_speed()  # before the slow imports below

from dotenv import load_dotenv
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator
import sim_requests
from request_limits import FORM_OVERHEAD, limited_route
from sim_requests import read_body

from session_auth import (
    LEGACY_TOKEN_COOKIE,
    PROOF_HEADER,
    SESSION_COOKIE,
    SESSIONS,
    Session,
    clear_cookie,
    set_session_cookie,
)
from security_config import (
    ALL_SCOPES,
    ALLOWED_EXTENSIONS,
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_VIDEO_EXTENSIONS,
    DATA_DIR,
    GLOBAL_INFERENCE_MANAGER,
    OperationCancelledError,
    GLOBAL_RATE_LIMITER,
    GLOBAL_STORAGE_MANAGER,
    InvalidMediaError,
    MAX_IMAGE_HEIGHT,
    MAX_IMAGE_WIDTH,
    MAX_JUNCTION_NAME_LENGTH,
    MAX_STORAGE_BYTES,
    MAX_UPLOAD_SIZE_BYTES,
    MAX_VIDEO_UPLOAD_SIZE_BYTES,
    MAX_VEHICLE_COUNT,
    RATE_LIMIT_DEFAULTS,
    SCOPE_ADMIN,
    SCOPE_INFERENCE_WRITE,
    SCOPE_READ,
    SCOPE_REPORTS_WRITE,
    cleanup_storage,
    get_allowed_hosts,
    get_allowed_origins,
    get_or_create_api_token,
    get_token_scopes,
    is_real_folder,
    _report_file_lock,
    DamagedReportError,
    open_report,
    retire_leaked_token,
    sanitize_junction_name,
    save_report_atomic,
    secure_file_permissions,
    validate_image_file,
    validate_video_file,
    verify_magic_bytes,
    client_identity,
    verify_media_ticket,
)
from services.analysis_jobs import AnalysisError, AnalysisJob, AnalysisJobRunner
from services.detection import (
    ModelUnavailableError,
    analyse_image,
    analyse_video,
    get_detection_status,
    warmup_model,
)
from services.error_log import configure_error_log
from services.media_metadata import remove_private_metadata
from services.video_tracker import (
    analyse_multi_directional_videos,
    load_camera_geometry,
    save_approach_zone,
)
from services.planning import (
    DEFAULT_ALL_RED_SECONDS,
    DEFAULT_GREEN_BUDGET,
    DEFAULT_YELLOW_SECONDS,
    DIRECTIONS,
    calculate_green_times,
    create_signal_plan,
)

BASE_DIR = Path(__file__).resolve().parent
env_path = BASE_DIR / ".env"
load_dotenv(env_path)
secure_file_permissions(env_path)
UPLOAD_DIR = DATA_DIR / "uploads"
REPORT_DIR = DATA_DIR / "reports"
LOGGER = logging.getLogger("urban_flow.backend")
# After load_dotenv, so that backend/.env can set the limits
JOBS = AnalysisJobRunner()

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)
if is_real_folder(UPLOAD_DIR):
    secure_file_permissions(UPLOAD_DIR)  # new uploads and pictures inherit it: only for the current user

CLEANUP_SECONDS = 30 * 60
CORRIDOR_SECONDS = 2.0  # as often as the corridor page asks
SHUTDOWN_SECONDS = 10  # for stopped analyses to delete their files


def _clean_up() -> None:
    cleanup_storage(UPLOAD_DIR, REPORT_DIR)
    GLOBAL_RATE_LIMITER.cleanup()


async def _regular_cleanup() -> None:
    """At the start, which also removes what an interrupted run has left, and then every half hour (UF-11)."""
    while True:
        try:
            await run_in_threadpool(_clean_up)
        except Exception:  # must never end the server or this loop
            LOGGER.exception("The regular cleanup failed")
        await asyncio.sleep(CLEANUP_SECONDS)


async def _keep_corridor_going() -> None:
    """Moves the corridor forward while the server runs, so that a GET request only has to read it (FM-3)."""
    while True:
        try:
            await run_in_threadpool(_update_corridor)
        except Exception:  # must never end the server or this loop
            LOGGER.exception("The corridor could not be updated")
        await asyncio.sleep(CORRIDOR_SECONDS)


@contextmanager
def _stop_jobs_on_signal():
    """
    Stop the analyses as soon as the server is told to end. The server itself first waits for all open requests, and a
    request lasts as long as its analysis (UF-13).
    """
    if threading.current_thread() is not threading.main_thread():
        yield  # only the main thread gets signals
        return
    loop, before = asyncio.get_running_loop(), {}

    def stop(number, frame):
        loop.call_soon_threadsafe(JOBS.cancel_all)  # not here: the interrupted code may hold a lock
        before[number](number, frame)

    for number in {signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", signal.SIGTERM)}:
        if callable(signal.getsignal(number)):
            before[number] = signal.signal(number, stop)
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_error_log()
    # Settle the master token before the first request; a possibly disclosed one is replaced here.
    get_or_create_api_token()
    warmup_model(async_mode=True)
    cleaner = asyncio.create_task(_regular_cleanup())
    corridor = asyncio.create_task(_keep_corridor_going())
    try:
        with _stop_jobs_on_signal():
            yield
    finally:
        cleaner.cancel()
        corridor.cancel()
        JOBS.cancel_all()
        await JOBS.wait_until_idle(SHUTDOWN_SECONDS)
        JOBS.open()  # for the next server in the same process


from services.camera_health import CAMERA_MONITOR, assess_frame
from services.vit_camera import MAX_CAMERA_PICTURE_BYTES, CameraZoneInput, PictureError, count_in_zone, parse_zone, read_picture
from services.vit_controller import VitControlInput, control_network

app = FastAPI(
    title="Adaptive Traffic Signal System",
    description="Deterministic traffic signal timing recommendations with local YOLOv8 analysis.",
    version="1.0.0",
    docs_url="/docs" if os.getenv("URBAN_FLOW_ENV") == "development" else None,
    redoc_url="/redoc" if os.getenv("URBAN_FLOW_ENV") == "development" else None,
    openapi_url="/openapi.json" if os.getenv("URBAN_FLOW_ENV") == "development" else None,
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    readable_errors = []
    for err in errors:
        loc = " -> ".join(str(l) for l in err.get("loc", []) if l != "body")
        msg = err.get("msg", "Invalid value")
        readable_errors.append(f"{loc}: {msg}" if loc else msg)
    safe_error_str = "; ".join(readable_errors) or "Request validation failed."
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"ok": False, "error": safe_error_str, "detail": safe_error_str},
    )


@app.exception_handler(HTTPException)
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: HTTPException | StarletteHTTPException):
    detail_msg = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={"ok": False, "error": detail_msg, "detail": exc.detail},
        headers=getattr(exc, "headers", None) or {},
    )


@app.exception_handler(DamagedReportError)
async def damaged_report_handler(request: Request, exc: DamagedReportError):
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})


@app.exception_handler(AnalysisError)
async def analysis_error_handler(request: Request, exc: AnalysisError):
    return JSONResponse(status_code=exc.status_code, content=exc.body(), headers=exc.headers)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    LOGGER.exception("Unhandled server exception on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "ok": False,
            "error": "An internal server error occurred. Please check server logs.",
            "detail": "An internal server error occurred. Please check server logs.",
        },
    )

# 1. CORS Configuration (Finding 1: Explicit origins only, NO wildcard)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "OPTIONS"],
    # Never add X-UF-Session: pages of other origins must not be able to send it (UF-10)
    allow_headers=["Content-Type", "Authorization", "X-API-Token", "X-Request-ID"],
)


def _compute_index_script_hashes() -> str:
    import base64 as _b64
    import hashlib as _hl
    candidates = [
        Path(__file__).resolve().parent.parent / "frontend" / "dist" / "client" / "index.html",
        Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Urban Flow" / "frontend" / "dist" / "client" / "index.html",
    ]
    idx_file = next((p for p in candidates if p.is_file()), None)
    if not idx_file:
        return ""
    try:
        html = idx_file.read_text(encoding="utf-8")
        scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S)
        # HTML5 parser replaces U+0000 with U+FFFD in script text before CSP hash evaluation
        hashes = [
            f"'sha256-{_b64.b64encode(_hl.sha256(s.replace(chr(0), chr(0xFFFD)).encode('utf-8')).digest()).decode()}'"
            for s in scripts
        ]
        return (" " + " ".join(hashes)) if hashes else ""
    except Exception:
        return ""


_INDEX_SCRIPT_CSP_HASHES = _compute_index_script_hashes()


# VIT campus simulation, embedded in the app as a sandboxed frame at /vit-sim/
VIT_SIM_DIR = Path(__file__).resolve().parent.parent / "vit_sim"


# No page needs plugins, another base address or forms that leave the page. default-src does not cover the last two.
_CSP_NEVER = "object-src 'none'; base-uri 'none'; form-action 'none'"


def _build_vit_sim_csp() -> str:
    """
    Allow exactly what the simulation loads (FM-1, VM-3). Its libraries and fonts are in vit_sim/vendor, so no
    script, style or font comes from the internet. Only map pictures do, and pictures cannot run anything.
    The sandbox gives the page an origin of its own: it cannot reach the app around it or its session.
    """
    import base64 as _b64
    import hashlib as _hl

    hashes = ""
    page = VIT_SIM_DIR / "index.html"
    if page.is_file():
        for body in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", page.read_text(encoding="utf-8"), re.S):
            hashes += f" 'sha256-{_b64.b64encode(_hl.sha256(body.encode('utf-8')).digest()).decode()}'"
    return (
        "default-src 'self'; "
        f"script-src 'self'{hashes}; "
        "style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; "
        "img-src 'self' data: blob: https://mt1.google.com/vt/ https://tile.openstreetmap.org "
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/; "
        f"media-src 'self' blob:; connect-src 'self' blob: data:; frame-src 'none'; {_CSP_NEVER}; frame-ancestors 'self'; "
        "sandbox allow-scripts allow-downloads allow-popups allow-popups-to-escape-sandbox"
    )


_VIT_SIM_CSP = _build_vit_sim_csp()


# 2. Security Headers & CSRF / Origin Validation Middleware (Finding 1 & 9)
@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # Host header validation for local server protection (R5 Part B)
    refused = None  # an answer that is given at once. It gets the same security headers as every other (UF-25)
    host_header = request.headers.get("host", "")
    if host_header.strip().lower() not in get_allowed_hosts():
        LOGGER.warning("Rejected request with unauthorized Host header: %.200r", host_header)
        refused = JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": "Bad Request: Invalid Host header."},
        )

    # Applies to every address and method, so a new endpoint cannot forget it (UF-10)
    elif _is_forged(request):
        LOGGER.warning("Rejected %s %s: not sent by one of the app's own pages (origin %.200r)",
                       request.method, request.url.path, request.headers.get("origin"))
        refused = JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": "Forbidden: Request origin is not authorized."},
        )

    request.state.auth = None
    response = refused if refused is not None else await call_next(request)

    if request.url.path.startswith("/api/"):
        # Replace the session id from time to time. A handler that already changed the cookie has priority.
        auth = request.state.auth
        if auth and auth.session and auth.session.needs_rotation and "set-cookie" not in response.headers:
            new_id = SESSIONS.rotate(auth.session)
            if new_id:
                set_session_cookie(response, new_id, auth.session.expires_at)
    if refused is None and LEGACY_TOKEN_COOKIE in request.cookies:
        # A browser that still holds the current master token proves that the token has leaked
        retire_leaked_token(request.cookies[LEGACY_TOKEN_COOKIE])
        clear_cookie(response, LEGACY_TOKEN_COOKIE)

    # Inject security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    is_vit_sim = request.url.path.startswith("/vit-sim/")
    response.headers["X-Frame-Options"] = "SAMEORIGIN" if is_vit_sim else "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        # Reports and plans are per-user data: never let a browser or proxy cache them
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    if is_vit_sim:
        response.headers["Cache-Control"] = "no-cache"
        response.headers["Content-Security-Policy"] = _VIT_SIM_CSP
        # The sandboxed page counts as a foreign page for its own pictures and data. These files are public.
        response.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
        if request.headers.get("origin") == "null":
            response.headers["Access-Control-Allow-Origin"] = "null"
            if "access-control-allow-credentials" in response.headers:
                del response.headers["access-control-allow-credentials"]
        if "vary" not in response.headers:
            response.headers["Vary"] = "Origin"
    if "Content-Security-Policy" not in response.headers:
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data: blob:; "
            "media-src 'self' blob:; "
            f"script-src 'self'{_INDEX_SCRIPT_CSP_HASHES}; "
            "style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; "
            "frame-src 'self' http://127.0.0.1:8765; "
            f"connect-src 'self'; {_CSP_NEVER}; frame-ancestors 'none'"
        )
    return response


# 3. Authentication & Scoped Authorization Dependencies (R1 & R2)
@dataclass(frozen=True)
class AuthContext:
    """Who is calling and what they may do. Never contains the presented secret."""
    method: str  # "token" (scripts, tools) or "session" (signed-in browser)
    scopes: frozenset[str]
    session: Optional[Session] = None


SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _is_own_page(request: Request) -> bool:
    """
    SameSite cookies are also sent by pages on other ports of this computer. Requests that change something
    with a session must therefore come from one of the app's own pages. Browsers always send this information;
    if both headers are missing, the answer is no.
    """
    origins, site = request.headers.getlist("origin"), request.headers.get("sec-fetch-site")
    if site is not None and site != "same-origin":
        return False
    return all(origin in get_allowed_origins() for origin in origins) if origins else site == "same-origin"


def _is_forged(request: Request) -> bool:
    """
    CSRF, first part (UF-10): where does a changing request come from? This never proves who is calling. The second
    part is the secret of the session in the X-UF-Session header, which authenticate() checks: it is random, belongs
    to one sign-in, and other origins can neither read it nor send that header (see allow_headers above).
    """
    if request.method in SAFE_METHODS:
        return False
    if any(origin not in get_allowed_origins() for origin in request.headers.getlist("origin")):
        return True
    # A browser adds cookies by itself, but never a token header. Only cookies can be abused by another page.
    by_token = request.headers.get("x-api-token") or request.headers.get("authorization")
    return SESSION_COOKIE in request.cookies and not by_token and not _is_own_page(request)


def authenticate(request: Request) -> Optional[AuthContext]:
    """
    Identify the caller. Accepted credentials:
      1. X-API-Token header, or Authorization: Bearer <token>  (master or scoped token)
      2. the session cookie of a signed-in browser together with its X-UF-Session header
    A wrong token header is final; it never falls back to the cookie. Tokens in cookies or in the
    query string are not accepted.
    """
    candidate = request.headers.get("x-api-token")
    authorization = request.headers.get("authorization")
    if not candidate and authorization:
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            candidate = parts[1]
    if candidate or authorization:
        scopes = get_token_scopes(candidate)
        context = AuthContext("token", frozenset(scopes)) if scopes else None
    else:
        session = SESSIONS.get(request.cookies.get(SESSION_COOKIE), request.headers.get(PROOF_HEADER))
        context = AuthContext("session", session.scopes, session) if session else None
    request.state.auth = context
    return context


def require_auth(request: Request) -> AuthContext:
    """Rejects callers without a valid token or session."""
    context = authenticate(request)
    if context is None:
        # Counted here, before the endpoint runs. Only failures count: another program of the same computer or
        # office must not be able to lock out a signed-in user by sending wrong tokens.
        enforce_rate_limit(request, category="auth_failure")
        LOGGER.warning("Authentication failure for %s %s from %s", request.method, request.url.path, client_of(request))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Sign in again, or send a valid API token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return context


def require_scope(required_scope: str):
    """
    Enforces scoped authorization (R1).
    Validates that the presented token or session holds the required permission scope.
    """
    def _check_scope(request: Request, auth: Annotated[AuthContext, Depends(require_auth)]) -> AuthContext:
        if required_scope not in auth.scopes:
            LOGGER.warning("Caller lacks required scope '%s' on %s", required_scope, request.url.path)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: Token lacks required scope '{required_scope}'.",
            )
        return auth
    return _check_scope


# 4. Rate Limiting Helper (Finding 5)
def client_of(request: Request) -> str:
    return client_identity(request.client.host if request.client else None, request.headers.getlist("x-forwarded-for"))


def enforce_rate_limit(request: Request, category: str = "general") -> None:
    client_ip = client_of(request)
    max_reqs, window_sec = RATE_LIMIT_DEFAULTS.get(category, RATE_LIMIT_DEFAULTS["general"])
    allowed, retry_after = GLOBAL_RATE_LIMITER.is_allowed(f"{client_ip}:{category}", max_reqs, window_sec)
    if not allowed:
        LOGGER.warning("Rate limit exceeded for %s on %s (%s)", client_ip, request.url.path, category)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many requests for '{category}'. Please wait {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )


# 5. Pydantic Models with Strict Input Validation (Finding 10)
class CountsInput(BaseModel):
    junction_name: str = Field(default="Demo Junction", min_length=1, max_length=100)
    counts: dict[str, int]
    green_budget: int = Field(default=DEFAULT_GREEN_BUDGET, ge=40, le=600)
    yellow_seconds: int = Field(default=DEFAULT_YELLOW_SECONDS, ge=1, le=10)
    all_red_seconds: int = Field(default=DEFAULT_ALL_RED_SECONDS, ge=0, le=10)

    @field_validator("counts", mode="before")
    @classmethod
    def validate_counts_dict(cls, val: Any) -> dict[str, int]:
        if not isinstance(val, dict) or set(val.keys()) != set(DIRECTIONS):
            raise ValueError("Counts must include North, South, East, and West.")
        cleaned = {}
        for d in DIRECTIONS:
            v = val[d]
            # Reject booleans explicitly (Pydantic int coercion prevention)
            if isinstance(v, bool):
                raise ValueError(f"Vehicle count for {d} cannot be a boolean.")
            if not isinstance(v, int) or v < 0:
                raise ValueError(f"Vehicle count for {d} must be a non-negative integer.")
            if v > MAX_VEHICLE_COUNT:
                raise ValueError(f"Vehicle count for {d} exceeds maximum limit of {MAX_VEHICLE_COUNT}.")
            cleaned[d] = v
        return cleaned

    @field_validator("junction_name")
    @classmethod
    def sanitize_name(cls, val: str) -> str:
        return sanitize_junction_name(val)


class CycleUpdateInput(BaseModel):
    green_budget: int = Field(default=DEFAULT_GREEN_BUDGET, ge=40, le=600)
    yellow_seconds: int = Field(default=DEFAULT_YELLOW_SECONDS, ge=1, le=10)
    all_red_seconds: int = Field(default=DEFAULT_ALL_RED_SECONDS, ge=0, le=10)


def _validate_counts(counts: dict[str, int]) -> dict[str, int]:
    if not isinstance(counts, dict) or set(counts) != set(DIRECTIONS):
        raise HTTPException(status_code=422, detail="Provide counts for North, South, East, and West.")
    for d in DIRECTIONS:
        val = counts[d]
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise HTTPException(status_code=422, detail="Vehicle counts must be non-negative integers.")
        if val > MAX_VEHICLE_COUNT:
            raise HTTPException(status_code=422, detail=f"Vehicle count for {d} exceeds maximum limit of {MAX_VEHICLE_COUNT}.")
    return {direction: int(counts[direction]) for direction in DIRECTIONS}


# 6. Secure Upload Handling with Streaming, Magic Bytes & Size Limits (Findings 4, 7, 12)
def _check_suffix(file: UploadFile, allowed_suffixes: set[str], label: str = "") -> str:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed_suffixes or suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{label}Unsupported file type. Use: {', '.join(sorted(allowed_suffixes))}.",
        )
    return suffix


async def _store_upload(
    job: AnalysisJob,
    file: UploadFile,
    allowed_suffixes: set[str],
    max_bytes: int = MAX_UPLOAD_SIZE_BYTES,
    label: str = "",
) -> tuple[Path, str]:
    """Check an upload and save it. Returns the file and the SHA-256 of its content.
    The job owns the file and deletes it if the request fails."""
    suffix = _check_suffix(file, allowed_suffixes, label)
    too_large = HTTPException(
        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        detail=f"{label}Upload exceeds the {max_bytes // (1024 * 1024)} MB limit.",
    )
    if (file.size or 0) > max_bytes:
        raise too_large

    # Reserve capacity under the 500 MB storage budget (R4)
    reserved, res_id = GLOBAL_STORAGE_MANAGER.reserve(max(file.size or 0, 10 * 1024 * 1024))
    if not reserved:
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail="Storage quota exceeded (500 MB limit reached). Automatic cleanup was unable to free enough space.",
        )

    # Unpredictable name, independent of the name the user gave
    filename = f"{uuid.uuid4().hex}{suffix}"
    destination = job.own(UPLOAD_DIR / filename)
    temp_destination = job.own(UPLOAD_DIR / f".tmp_{filename}")
    size = 0
    digest = hashlib.sha256()
    header_bytes = b""
    base_usage = GLOBAL_STORAGE_MANAGER.calculate_usage()
    try:
        with temp_destination.open("xb") as output:  # x: never write into a file or link that is already there
            while chunk := await file.read(64 * 1024):  # 64 KB chunks
                size += len(chunk)
                if size > max_bytes:
                    raise too_large
                if base_usage + size > MAX_STORAGE_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                        detail="Storage quota exceeded (500 MB limit reached).",
                    )
                header_bytes = header_bytes or chunk[:32]
                digest.update(chunk)
                output.write(chunk)

        if size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=f"{label}The uploaded file is empty."
            )
        if not verify_magic_bytes(header_bytes, suffix):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{label}File content does not match expected format for {suffix}. Upload rejected.",
            )

        # Deep verification decodes the file, so it runs in the worker and not in the server loop
        try:
            await job.run(validate_image_file if suffix in ALLOWED_IMAGE_EXTENSIONS else validate_video_file, temp_destination)
            await job.run(remove_private_metadata, temp_destination, suffix)  # place, time and device (UF-20)
        except InvalidMediaError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{label}{exc}") from exc
        os.replace(temp_destination, destination)
        GLOBAL_STORAGE_MANAGER.hold(destination)
    finally:
        GLOBAL_STORAGE_MANAGER.release(res_id)
        await file.close()
    return destination, digest.hexdigest()


def is_path_contained(base_dir: Path, target: Path) -> bool:
    """
    Establish genuine filesystem directory containment.
    Verifies that target resolves strictly inside base_dir, preventing prefix confusion,
    directory traversal sequences (../ or ..\\), and symlink boundary escapes.
    """
    try:
        resolved_base = base_dir.resolve()
        resolved_target = target.resolve()
        return resolved_target.is_relative_to(resolved_base) and resolved_target != resolved_base
    except (ValueError, AttributeError, OSError, RuntimeError):
        return False


# Limits for all request bodies (UF-11). An upload address must be listed here, all others take small JSON messages.
# Small pictures of junction cameras. They are checked in memory and need no place among the analysis jobs.
CAMERA_UPLOADS = {"/api/vit/camera-check": "camera_check", "/api/vit/camera-count": "camera_count"}


def _admit_upload(request: Request, size: int):
    """Everything that can refuse an upload without its content. Runs before the upload is received."""
    require_scope(SCOPE_INFERENCE_WRITE)(request, require_auth(request))
    camera = CAMERA_UPLOADS.get(request.url.path)
    enforce_rate_limit(request, category=camera or "inference")
    if camera:
        return nullcontext()
    return JOBS.admit(size)


UPLOAD_LIMITS = {
    **dict.fromkeys(CAMERA_UPLOADS, lambda: MAX_CAMERA_PICTURE_BYTES + FORM_OVERHEAD),
    "/api/analyse-image": lambda: MAX_UPLOAD_SIZE_BYTES + FORM_OVERHEAD,
    "/api/analyse-video": lambda: MAX_UPLOAD_SIZE_BYTES + FORM_OVERHEAD,
    # Four videos together must also fit into the storage of the app
    "/api/analyse-multi-video": lambda: min(4 * MAX_VIDEO_UPLOAD_SIZE_BYTES, MAX_STORAGE_BYTES) + FORM_OVERHEAD,
}
app.router.route_class = limited_route(UPLOAD_LIMITS, _admit_upload)


# 7. Secure Upload Serving Endpoint (R3, R2: Protected Media Serving)
@app.get("/api/uploads/{filename}")  # for signed-in browsers: their session cookie is only sent to /api (FM-2)
@app.get("/uploads/{filename}")
async def serve_upload(
    filename: str,
    request: Request,
    ticket: Annotated[Optional[str], Query()] = None,
):
    """
    Secure static upload file server (R3).
    Requires either:
      1. A token header or a signed-in session with read scope, or
      2. Short-lived HMAC media ticket via query parameter for safe web <img> rendering (R2).
    """
    enforce_rate_limit(request, category="general")
    # Strict filename format check first: only media extensions are eligible (R3)
    pattern = r"^[a-zA-Z0-9_-]+(\.(jpg|jpeg|png|mp4|avi))$"
    match = re.match(pattern, filename.lower())
    if not match:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")

    auth = authenticate(request)
    has_auth = bool(auth and SCOPE_READ in auth.scopes)
    has_ticket = bool(ticket and verify_media_ticket(filename, ticket))

    if not has_auth and not has_ticket:
        enforce_rate_limit(request, category="auth_failure")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Access to media requires valid authentication or a media ticket.",
        )

    target_path = UPLOAD_DIR / filename
    try:
        resolved_file_path = target_path.resolve()
    except (OSError, RuntimeError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")

    # Strict filesystem path containment check (replaces prefix matching; prevents prefix confusion)
    if not is_path_contained(UPLOAD_DIR, target_path):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    if not resolved_file_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")

    ext = match.group(1).lower()
    media_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".mp4": "video/mp4",
        ".avi": "video/x-msvideo",
    }
    content_type = media_types.get(ext, "application/octet-stream")

    response = FileResponse(path=resolved_file_path, media_type=content_type)
    response.headers["Content-Disposition"] = f'inline; filename="{resolved_file_path.name}"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    # Private media: a shared or kept copy would stay readable after signing out
    response.headers["Cache-Control"] = "private, no-store"
    return response


# 8. API Endpoints

@app.get("/api/health")
def health(request: Request) -> dict:
    """
    Health check endpoint (R3 & R4).
    Unauthenticated probes receive minimal status without disclosing internals.
    Authenticated requests receive complete diagnostics and safe storage metrics.
    """
    enforce_rate_limit(request, category="general")
    warmup_model(async_mode=True)
    auth = authenticate(request)
    if auth is None:
        return {
            "app": "urban_flow",
            "author": "Urban Flow",
            "copyright": "Copyright (c) 2026 Urban Flow. All rights reserved.",
            "status": "ok",
            "privacy_mode": "local_default",
            "storage": "local",
        }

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
        "analysis_jobs": JOBS.status(),
        "auth_method": auth.method,
    }


class SessionLoginInput(BaseModel):
    """The one-time code made by a launcher. The master token itself is never accepted from a page."""
    code: str = Field(min_length=1, max_length=256)


def _session_info(session: Optional[Session]) -> dict:
    if session is None:
        return {"authenticated": False}
    return {"authenticated": True, "scopes": sorted(session.scopes), "expires_at": int(session.expires_at)}


@app.get("/api/session")
def session_status(request: Request) -> dict:
    """Tells the page whether this browser is signed in. Never creates a session."""
    enforce_rate_limit(request, category="session")
    auth = authenticate(request)
    return _session_info(auth.session if auth else None)


@app.post("/api/session/login")
def session_login(payload: SessionLoginInput, request: Request, response: Response) -> dict:
    """The only place where a browser session starts. It needs proof of access to the master token."""
    enforce_rate_limit(request, category="session_login")
    if not _is_own_page(request):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden: Request origin is not authorized.")
    try:
        created = SESSIONS.create(launch_code=payload.code)
        if created:
            # A new sign-in always gets a new id and ends the one this browser had before.
            previous = SESSIONS.find(request.cookies.get(SESSION_COOKIE))
            if previous:
                SESSIONS.revoke(previous)
    except sqlite3.Error as exc:
        LOGGER.error("Session storage is unavailable: %s", exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Signing in is not possible right now.")
    session = SESSIONS.get(*created) if created else None
    if session is None:
        LOGGER.warning("Rejected sign-in from %s", client_of(request))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This sign-in link has expired or was already used. Start Urban Flow again.",
        )
    session_id, proof = created
    set_session_cookie(response, session_id, session.expires_at)
    return {**_session_info(session), "proof": proof}


@app.post("/api/session/logout")
def session_logout(request: Request, response: Response, auth: Annotated[AuthContext, Depends(require_auth)]) -> dict:
    """End this browser's session on the server, not only in the browser."""
    enforce_rate_limit(request, category="session")
    if auth.session:
        SESSIONS.revoke(auth.session)
    clear_cookie(response, SESSION_COOKIE)
    return {"authenticated": False}


@app.post("/api/session/revoke-all")
def session_revoke_all(request: Request, response: Response, auth: Annotated[AuthContext, Depends(require_auth)]) -> dict:
    """Sign out every browser, including this one."""
    enforce_rate_limit(request, category="session")
    if auth.session is None and SCOPE_ADMIN not in auth.scopes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden: Token lacks required scope 'admin'.")
    revoked = SESSIONS.revoke_all()
    clear_cookie(response, SESSION_COOKIE)
    return {"authenticated": False, "revoked": revoked}


@app.get("/api/copyright")
def get_copyright_info(request: Request = None) -> dict:
    if request:
        enforce_rate_limit(request, category="general")
    return {
        "project": "Urban Flow",
        "author": "Urban Flow",
        "email": "aggarwalharsh663@gmail.com",
        "copyright": "Copyright (c) 2026 Urban Flow. All rights reserved.",
        "license": "Urban Flow Proprietary License - Irrevocable Contributor IP Assignment",
        "terms": "All additions, modifications, or contributed files automatically vest sole copyright in Urban Flow.",
    }


@app.post("/api/calculate-signal-plan")
def calculate_plan(
    payload: CountsInput,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_REPORTS_WRITE))],
) -> dict:
    enforce_rate_limit(request, category="simulate")
    counts = _validate_counts(payload.counts)
    report = create_signal_plan(
        counts,
        payload.junction_name,
        green_budget=payload.green_budget,
        yellow_seconds=payload.yellow_seconds,
        all_red_seconds=payload.all_red_seconds,
    )
    return save_report_atomic(report, REPORT_DIR, source_channel="api")


@app.post("/api/simulate")
def simulate(
    payload: CountsInput,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_REPORTS_WRITE))],
) -> dict:
    enforce_rate_limit(request, category="simulate")
    counts = _validate_counts(payload.counts)
    report = create_signal_plan(
        counts,
        payload.junction_name,
        source="simulated",
        green_budget=payload.green_budget,
        yellow_seconds=payload.yellow_seconds,
        all_red_seconds=payload.all_red_seconds,
    )
    return save_report_atomic(report, REPORT_DIR, source_channel="api")


def _check_signal_settings(green_budget: int, yellow_seconds: int, all_red_seconds: int) -> None:
    """Refuse impossible timings before the analysis, not after minutes of work."""
    try:
        create_signal_plan(
            dict.fromkeys(DIRECTIONS, 0),
            green_budget=green_budget,
            yellow_seconds=yellow_seconds,
            all_red_seconds=all_red_seconds,
        )
    except ValueError as exc:  # with these fixed counts, only the text about the cycle budget is possible
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


async def _analyse(
    request: Request,
    file: UploadFile,
    expected_suffixes: set[str],
    video: bool,
    junction_name: str | None,
    green_budget: int = DEFAULT_GREEN_BUDGET,
    yellow_seconds: int = DEFAULT_YELLOW_SECONDS,
    all_red_seconds: int = DEFAULT_ALL_RED_SECONDS,
) -> dict:
    _check_suffix(file, expected_suffixes)
    _check_signal_settings(green_budget, yellow_seconds, all_red_seconds)

    async with JOBS.job(request, "video" if video else "image") as job:
        cleanup_storage(UPLOAD_DIR, REPORT_DIR)
        path, digest = await _store_upload(job, file, expected_suffixes)
        job.claim(f"{job.kind}:{digest}")
        # Local YOLO analysis (all processing stays on this device)
        result = await job.run(
            analyse_video if video else analyse_image, path, UPLOAD_DIR, cancellation_check=job.cancelled
        )
        clean_jname = sanitize_junction_name(
            junction_name or Path(file.filename or "Uploaded junction").stem.replace("_", " ").title()
        )
        report = create_signal_plan(
            result["counts"],
            junction_name=clean_jname,
            source="video" if video else "image",
            original_url=f"/uploads/{path.name}",
            annotated_url=f"/uploads/{result['annotated_filename']}",
            detection_count=result["total_count"],
            detections=result["detections"],
            analysis_note=result.get("analysis_note"),
            analysis_provider="local-yolo",
            green_budget=green_budget,
            yellow_seconds=yellow_seconds,
            all_red_seconds=all_red_seconds,
        )
        return save_report_atomic(report, REPORT_DIR, source_channel="api")


@app.post("/api/analyse-image")
async def analyse_image_endpoint(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
    file: Annotated[UploadFile, File(...)],
    junction_name: Annotated[str | None, Form()] = None,
    green_budget: Annotated[int, Form()] = DEFAULT_GREEN_BUDGET,
    yellow_seconds: Annotated[int, Form()] = DEFAULT_YELLOW_SECONDS,
    all_red_seconds: Annotated[int, Form()] = DEFAULT_ALL_RED_SECONDS,
) -> dict:
    return await _analyse(
        request=request,
        file=file,
        expected_suffixes=ALLOWED_IMAGE_EXTENSIONS,
        video=False,
        junction_name=junction_name,
        green_budget=green_budget,
        yellow_seconds=yellow_seconds,
        all_red_seconds=all_red_seconds,
    )


@app.post("/api/analyse-video")
async def analyse_video_endpoint(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
    file: Annotated[UploadFile, File(...)],
    junction_name: Annotated[str | None, Form()] = None,
    green_budget: Annotated[int, Form()] = DEFAULT_GREEN_BUDGET,
    yellow_seconds: Annotated[int, Form()] = DEFAULT_YELLOW_SECONDS,
    all_red_seconds: Annotated[int, Form()] = DEFAULT_ALL_RED_SECONDS,
) -> dict:
    return await _analyse(
        request=request,
        file=file,
        expected_suffixes=ALLOWED_VIDEO_EXTENSIONS,
        video=True,
        junction_name=junction_name,
        green_budget=green_budget,
        yellow_seconds=yellow_seconds,
        all_red_seconds=all_red_seconds,
    )


@app.post("/api/analyse-multi-video")
async def analyse_multi_video_endpoint(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
    north_file: Annotated[Optional[UploadFile], File()] = None,
    south_file: Annotated[Optional[UploadFile], File()] = None,
    east_file: Annotated[Optional[UploadFile], File()] = None,
    west_file: Annotated[Optional[UploadFile], File()] = None,
    junction_name: Annotated[str | None, Form()] = None,
    green_budget: Annotated[int, Form()] = DEFAULT_GREEN_BUDGET,
    yellow_seconds: Annotated[int, Form()] = DEFAULT_YELLOW_SECONDS,
    all_red_seconds: Annotated[int, Form()] = DEFAULT_ALL_RED_SECONDS,
    sample_fps: Annotated[float, Form()] = 2.0,
) -> dict:
    file_map = {
        "North": north_file,
        "South": south_file,
        "East": east_file,
        "West": west_file,
    }
    provided_files = {d: f for d, f in file_map.items() if f is not None and getattr(f, "filename", None)}
    if not provided_files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one directional video must be uploaded.",
        )

    # Check everything that needs no processing before a slot is taken
    for d, upload_file in provided_files.items():
        _check_suffix(upload_file, ALLOWED_VIDEO_EXTENSIONS, label=f"{d}: ")
    _check_signal_settings(green_budget, yellow_seconds, all_red_seconds)

    async with JOBS.job(request, "multi_video") as job:
        cleanup_storage(UPLOAD_DIR, REPORT_DIR)
        stored = {
            d: await _store_upload(
                job, upload_file, ALLOWED_VIDEO_EXTENSIONS, max_bytes=MAX_VIDEO_UPLOAD_SIZE_BYTES, label=f"{d}: "
            )
            for d, upload_file in provided_files.items()
        }
        saved_paths = {d: path for d, (path, _) in stored.items()}
        sample_fps = max(0.5, min(10.0, sample_fps))
        job.claim(f"{job.kind}:{sample_fps}:" + ",".join(f"{d}={digest}" for d, (_, digest) in stored.items()))
        sanitized_name = sanitize_junction_name(junction_name or "Multi-Camera Junction")
        result = await job.run(
            analyse_multi_directional_videos,
            saved_paths,
            UPLOAD_DIR,
            cancellation_check=job.cancelled,
            sample_fps=sample_fps,
        )

        report = create_signal_plan(
            result["counts"],
            junction_name=sanitized_name,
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
        report["original_files"] = {d: f"/uploads/{p.name}" for d, p in saved_paths.items() if p}
        try:
            target_jid = junction_name if junction_name in GLOBAL_TRAFFIC_INPUT.valid_junctions else "INT_B"
            obs_bundle = GLOBAL_TRAFFIC_INPUT.ingest_camera_analysis(
                junction_id=target_jid,
                analysis_result=result,
            )
            report["normalized_observation"] = obs_bundle
        except Exception as obs_exc:
            LOGGER.warning("Normalized camera observation ingestion skipped: %s", obs_exc)
        return save_report_atomic(report, REPORT_DIR, source_channel="api")


@app.get("/api/reports/{report_id}")
def get_report(
    report_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
) -> dict:
    enforce_rate_limit(request, category="reports")
    if not report_id.isalnum():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid report ID.")
    report_path = REPORT_DIR / f"{report_id}.json"
    if not is_path_contained(REPORT_DIR, report_path):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    if not report_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    return open_report(report_path)


def _one_change_at_a_time(endpoint):
    """Nobody else changes a report between reading and writing it, so no change gets lost (UF-22)."""
    @functools.wraps(endpoint)
    def locked(*args, **kwargs):
        with _report_file_lock:
            return endpoint(*args, **kwargs)
    return locked


@app.put("/api/reports/{report_id}/cycle")
@_one_change_at_a_time
def update_report_cycle(
    report_id: str,
    payload: CycleUpdateInput,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_REPORTS_WRITE))],
) -> dict:
    enforce_rate_limit(request, category="reports")
    if not report_id.isalnum():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid report ID.")
    report_path = REPORT_DIR / f"{report_id}.json"
    if not is_path_contained(REPORT_DIR, report_path):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    if not report_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")

    report = open_report(report_path)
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
        green_budget=payload.green_budget,
        yellow_seconds=payload.yellow_seconds,
        all_red_seconds=payload.all_red_seconds,
    )
    updated_report["report_id"] = report_id
    updated_report["analysed_at"] = report["analysed_at"]
    for field in ("directional_metrics", "annotated_files", "original_files"):
        if field in report:
            updated_report[field] = report[field]
    return save_report_atomic(updated_report, REPORT_DIR, source_channel="api")


@app.put("/api/reports/{report_id}/counts")
@_one_change_at_a_time
def update_report_counts(
    report_id: str,
    payload: CountsInput,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_REPORTS_WRITE))],
) -> dict:
    enforce_rate_limit(request, category="reports")
    if not report_id.isalnum():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid report ID.")
    report_path = REPORT_DIR / f"{report_id}.json"
    if not is_path_contained(REPORT_DIR, report_path):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    if not report_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")

    counts = _validate_counts(payload.counts)
    report = open_report(report_path)
    analysis_note = report.get("analysis_note") or ""
    review_note = (
        "Directional counts were reviewed and corrected manually; the original detections are unchanged."
    )
    if review_note not in analysis_note:
        analysis_note = f"{analysis_note.rstrip()} {review_note}".strip()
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
        green_budget=payload.green_budget,
        yellow_seconds=payload.yellow_seconds,
        all_red_seconds=payload.all_red_seconds,
    )
    updated_report["report_id"] = report_id
    updated_report["analysed_at"] = report["analysed_at"]
    for field in ("directional_metrics", "annotated_files", "original_files"):
        if field in report:
            updated_report[field] = report[field]
    return save_report_atomic(updated_report, REPORT_DIR, source_channel="api")


@app.get("/api/directions")
def get_directions(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
) -> dict:
    enforce_rate_limit(request, category="general")
    return {"directions": list(DIRECTIONS)}


@app.post("/api/vit/control")
def vit_control(
    request: Request,
    payload: VitControlInput,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
) -> dict:
    """Decide the light of every junction in the VIT campus simulation from its live traffic."""
    enforce_rate_limit(request, category="vit_control")
    cameras = CAMERA_MONITOR.snapshot(payload.session)
    return {"commands": control_network([j.model_dump() for j in payload.junctions], cameras), "cameras": cameras}


def _picture_step(work, *args):
    """Runs one step of services.vit_camera. Its errors get their HTTP status."""
    try:
        return work(*args)
    except PictureError as error:
        headers = {"Retry-After": "5"} if error.status == 429 else None
        raise HTTPException(status_code=error.status, detail=str(error), headers=headers) from error


@app.post("/api/vit/camera-check")
def vit_camera_check(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
    session: Annotated[str, Form(pattern=r"^[\w-]{1,40}$")],
    camera: Annotated[str, Form(pattern=r"^J\d{1,6}:[0-7]$")],
    frame_time: Annotated[Optional[float], Form()] = None,
    file: Annotated[Optional[UploadFile], File()] = None,
) -> dict:
    """Judge the newest picture of one junction camera. No picture at all means the camera is offline."""
    result = assess_frame(_picture_step(read_picture, file.file)) if file is not None else {"status": "offline"}
    return {**result, **CAMERA_MONITOR.record(session, camera, result["status"], frame_time)}


@app.post("/api/vit/camera-count")
def vit_camera_count(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
    zone: Annotated[str, Form(max_length=2000)],
    file: Annotated[UploadFile, File()],
) -> dict:
    """Count the vehicles inside the counting area of one camera picture."""
    area = _picture_step(parse_zone, zone)
    frame = _picture_step(read_picture, file.file)
    return {**assess_frame(frame), **_picture_step(count_in_zone, frame, area, JOBS.limits.image_timeout)}


@app.get("/api/camera-zones")
def get_camera_zones(request: Request, auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))]) -> dict:
    enforce_rate_limit(request, category="general")
    return {"zones": {d: load_camera_geometry(d).approach_zone for d in DIRECTIONS}}


@app.put("/api/camera-zones/{direction}")
def put_camera_zone(
    direction: str,
    payload: CameraZoneInput,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_REPORTS_WRITE))],
) -> dict:
    """Save the counting area of one approach camera. Video analysis then counts only inside it."""
    enforce_rate_limit(request, category="general")
    if direction not in DIRECTIONS:
        raise HTTPException(status_code=404, detail="Unknown direction.")
    try:
        save_approach_zone(direction, payload.points)
    except (OSError, ValueError) as error:
        LOGGER.error("Could not save the counting area: %s", error)
        raise HTTPException(status_code=500, detail="The counting area could not be saved.") from error
    return get_camera_zones(request, auth)


if VIT_SIM_DIR.is_dir():
    app.mount("/vit-sim", StaticFiles(directory=str(VIT_SIM_DIR), html=True), name="vit_sim")


TRAFFIC_SIM_BASE = "http://127.0.0.1:8765"

class _AddOnMissing:
    def __getattr__(self, name: str):
        raise HTTPException(status_code=503, detail="The corridor simulator add-on is not installed.")


# The corridor simulator is an optional add-on. Without its modules the rest of the app still
# runs and only the corridor endpoints answer 503.
try:
    from sim_bridge_client import OPERATIONS as SIM_OPERATIONS, KeyUnavailable, SimBridgeClient
    from services.traffic_input import TrafficInputManager
    from services.corridor_runtime import CorridorRuntime

    SIM_BRIDGE_CLIENT = SimBridgeClient(base_url=TRAFFIC_SIM_BASE, timeout=1.5)
    GLOBAL_TRAFFIC_INPUT = TrafficInputManager()
    GLOBAL_CORRIDOR_RUNTIME = CorridorRuntime()
except ModuleNotFoundError as exc:
    if exc.name not in {"sim_bridge_client", "services.traffic_input", "services.corridor_runtime"}:
        raise
    LOGGER.warning("Corridor simulator add-on is not installed (%s missing).", exc.name)

    SIM_BRIDGE_CLIENT = GLOBAL_TRAFFIC_INPUT = GLOBAL_CORRIDOR_RUNTIME = _AddOnMissing()
    SIM_OPERATIONS = {}
    KeyUnavailable = RuntimeError


async def _proxy_sim_request(auth: AuthContext, operation: str, payload: Optional[dict] = None) -> tuple[int, dict]:
    """
    The only way from an endpoint to the simulator (FH-2). `operation` is a name from SIM_OPERATIONS, never something
    a caller sent. Its right is checked here again, so an endpoint for reading cannot change anything by mistake.
    """
    call = SIM_BRIDGE_CLIENT.call  # answers 503 if the add-on is not installed
    if SIM_OPERATIONS[operation].scope not in auth.scopes:
        LOGGER.warning("Refused simulator operation %s: missing scope", operation)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden: Token lacks the required scope.")
    return await run_in_threadpool(call, operation, payload)


def _sim_answer(code: int, body: dict, fallback: str) -> dict:
    """The simulator's answer, or an error that fits this API."""
    if code < 400:
        return body
    if code in (400, 404, 409, 422, 429):
        raise HTTPException(status_code=code, detail=body.get("msg") or fallback)
    # 401 or 403 means that the backend's own key was refused. The browser must not take that for its own sign-in.
    raise HTTPException(status_code=503 if code == 503 else 502, detail=body.get("msg") if code in (502, 503) else fallback)


def _simulator_junctions() -> list:
    """The current traffic of the simulator, or nothing if it cannot be reached."""
    code, body = SIM_BRIDGE_CLIENT.get_junction_states(GLOBAL_TRAFFIC_INPUT.valid_junctions)
    return body["junctions"] if code == 200 and isinstance(body.get("junctions"), list) else []


_corridor_signals: Optional[dict] = None  # the lights of the simulator at the last step


def _decide_corridor() -> None:
    """Decide with the traffic that is stored. Quick, because it asks nobody."""
    observations = GLOBAL_TRAFFIC_INPUT.get_all_observations()["junctions"]
    GLOBAL_CORRIDOR_RUNTIME.evaluate(observations, sim_signals=_corridor_signals)


def _update_corridor() -> None:
    """
    One step of the corridor: take over the simulator's traffic if it is the source, then decide. The server's clock
    calls this. A POST request decides again at once, and a GET request never does (FM-3). If the simulator cannot be
    reached, the last values stay.
    """
    global _corridor_signals
    if isinstance(SIM_BRIDGE_CLIENT, _AddOnMissing):
        return
    if GLOBAL_TRAFFIC_INPUT.active_source == "simulation":
        try:
            GLOBAL_TRAFFIC_INPUT.ingest_simulation_states(_simulator_junctions())
        except ValueError as exc:
            LOGGER.info("Skipping invalid simulation state snapshot: %s", exc)
    _corridor_signals = None
    if any(o["is_fresh"] for o in GLOBAL_TRAFFIC_INPUT.get_all_observations()["junctions"].values()):
        code, state = SIM_BRIDGE_CLIENT.call("state")  # without new traffic the simulator is left alone
        if code == 200 and isinstance(state.get("signals"), dict):
            _corridor_signals = state["signals"]
    _decide_corridor()


@app.get("/api/simulator/state")
async def get_simulator_state(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    if isinstance(SIM_BRIDGE_CLIENT, _AddOnMissing):
        return {"connected": False, "state": None, "msg": "The corridor simulator add-on is not installed."}
    code, body = await _proxy_sim_request(auth, "state")
    if code == 200:
        return {"connected": True, "state": body}
    return {"connected": False, "state": None, "msg": body.get("msg", "Offline")}


@app.post("/api/simulator/link")
def simulator_link(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
) -> dict:
    """
    One-time address that signs one browser tab or frame in to the 3D simulator.
    The caller's own rights decide the role: without write access the page can only be watched.
    """
    enforce_rate_limit(request, category="session")
    role = "operator" if SCOPE_INFERENCE_WRITE in auth.scopes else "viewer"
    try:
        return {"url": SIM_BRIDGE_CLIENT.page_url(role), "role": role}
    except KeyUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))


@app.post("/api/simulator/corridor")
async def sync_simulator_corridor(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.Corridor)
    return _sim_answer(*await _proxy_sim_request(auth, "corridor", payload), "Failed to configure simulator corridor")


@app.post("/api/simulator/select_junction")
async def select_simulator_junction(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.SelectJunction)
    return _sim_answer(*await _proxy_sim_request(auth, "select_junction", payload), "Failed to select junction")


@app.get("/api/v1/bridge/health")
async def bridge_health(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    _, body = await _proxy_sim_request(auth, "health")
    return {"bridge_health": SIM_BRIDGE_CLIENT.get_health_status(), **body}


@app.get("/api/v1/bridge/junctions")
async def bridge_junctions(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    return _sim_answer(*await _proxy_sim_request(auth, "junctions"), "Failed to read junction states")


@app.get("/api/v1/bridge/metrics")
async def bridge_metrics(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    return _sim_answer(*await _proxy_sim_request(auth, "metrics"), "Failed to read simulation metrics")


@app.post("/api/v1/bridge/signal-decision")
async def bridge_signal_decision(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.SignalDecision)
    return _sim_answer(*await _proxy_sim_request(auth, "signal_decision", payload), "Signal decision rejected")


@app.post("/api/v1/bridge/platoon")
async def bridge_platoon_event(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.PlatoonEvent)
    return _sim_answer(*await _proxy_sim_request(auth, "platoon", payload), "Platoon event rejected")


@app.post("/api/v1/bridge/emergency")
async def bridge_emergency_event(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.EmergencyEvent)
    return _sim_answer(*await _proxy_sim_request(auth, "emergency", payload), "Emergency event rejected")


@app.post("/api/v1/bridge/control")
async def bridge_control(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.BridgeControl)
    return _sim_answer(*await _proxy_sim_request(auth, "control", payload), "Control request rejected")


@app.get("/api/v1/traffic-input/status")
async def traffic_input_status(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    return GLOBAL_TRAFFIC_INPUT.get_source_status()


@app.post("/api/v1/traffic-input/source")
async def traffic_input_set_source(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.TrafficSource)
    try:
        active = GLOBAL_TRAFFIC_INPUT.set_active_source(payload["source"])
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    _decide_corridor()
    return {"ok": True, "active_source": active}


@app.get("/api/v1/traffic-input/observations")
async def traffic_input_observations(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
    source: Optional[str] = Query(default=None),
    junction_id: Optional[str] = Query(default=None),
):
    enforce_rate_limit(request, category="general")
    target_src = (source or GLOBAL_TRAFFIC_INPUT.active_source).strip().lower()
    live: dict[str, dict] = {}
    if target_src == "simulation":  # shown as it is now, but not stored: a GET changes nothing (FM-3)
        try:
            live = GLOBAL_TRAFFIC_INPUT.preview_simulation_states(await run_in_threadpool(_simulator_junctions))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    try:
        if junction_id:
            obs = GLOBAL_TRAFFIC_INPUT.get_junction_observations(junction_id, source=target_src)
            obs = live.get(junction_id.strip(), obs)
            return {"active_source": GLOBAL_TRAFFIC_INPUT.active_source, "queried_source": target_src, "observation": obs}
        result = GLOBAL_TRAFFIC_INPUT.get_all_observations(source=target_src)
        result["junctions"].update(live)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.post("/api/v1/traffic-input/camera")
async def traffic_input_ingest_camera(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.CameraObservation)
    try:
        bundle = GLOBAL_TRAFFIC_INPUT.ingest_normalized_bundle(
            junction_id=payload["junction_id"],
            source="camera",
            approaches=payload.get("approaches"),
            timestamp=payload.get("timestamp"),
            observation_id=payload.get("observation_id"),
            expected_junction_id=payload.get("expected_junction_id"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    _decide_corridor()
    return {"ok": True, "observation": bundle}


@app.get("/api/v1/corridor/dashboard-state")
async def corridor_dashboard_state(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    sim_code, sim_state = await _proxy_sim_request(auth, "state")
    sim_connected = sim_code == 200 and isinstance(sim_state, dict)

    obs_all = GLOBAL_TRAFFIC_INPUT.get_all_observations()
    source_status = GLOBAL_TRAFFIC_INPUT.get_source_status()

    return {
        "bridge_health": SIM_BRIDGE_CLIENT.get_health_status(),
        "simulator": {
            "connected": sim_connected,
            "url": TRAFFIC_SIM_BASE,
            "state": sim_state if sim_connected else None,
        },
        "traffic_input": {
            **source_status,
            "observations": obs_all.get("junctions", {}),
        },
        **GLOBAL_CORRIDOR_RUNTIME.snapshot(),
    }


@app.post("/api/v1/corridor/control-mode")
async def corridor_set_control_mode(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.ControlMode)
    try:
        mode = GLOBAL_CORRIDOR_RUNTIME.set_control_mode(payload["mode"])
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # Sync simulator mode when connected (fixed vs coordinated)
    sim_mode = "fixed" if mode in ("fixed", "independent_adaptive") else "coordinated"
    await _proxy_sim_request(auth, "signal_mode", {"mode": sim_mode})
    _decide_corridor()
    return {"ok": True, "control_mode": mode, "simulator_signal_mode": sim_mode}


@app.post("/api/v1/corridor/scenario")
async def corridor_select_scenario(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.Scenario)
    sc_id = payload["scenario"]
    code, body = await _proxy_sim_request(auth, "scenario", payload)
    if code == 400:  # the simulator does not know this scenario
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=body["msg"])
    if code > 400:  # the scenario runs in the simulator only, so the old one stays (FM-3)
        current = GLOBAL_CORRIDOR_RUNTIME.snapshot()["scenario"]
        return {"ok": False, "scenario": current, "simulator_synced": False, "msg": body.get("msg", "Simulator offline")}
    GLOBAL_CORRIDOR_RUNTIME.set_scenario(sc_id)
    return {"ok": True, "scenario": sc_id, "simulator_synced": True}


@app.post("/api/v1/corridor/emergency/simulate")
async def corridor_simulate_emergency(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await read_body(request, sim_requests.SimulateEmergency, empty={})
    try:
        res = GLOBAL_CORRIDOR_RUNTIME.trigger_simulated_emergency(
            source_junction=payload["source_junction"],
            destination_route=payload["destination_route"],
            approach=payload["approach"].upper(),
            eta_seconds=payload["eta_seconds"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    ev = dict(res["event"])
    ev["schema_version"] = "1.0.0"
    ev["message_id"] = f"sim_emg_{ev['emergency_id']}"
    sim_code, sim_body = await _proxy_sim_request(auth, "emergency", ev)
    _decide_corridor()
    return {"ok": True, **res, "simulator_forwarded": sim_code == 200, "simulator_response": sim_body}


# --- Static Frontend SPA Mounting (Single-Process & Smart App Control Compliant Mode) ---
_frontend_candidates = [
    Path(__file__).resolve().parent.parent / "frontend" / "dist" / "client",
    Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Urban Flow" / "frontend" / "dist" / "client",
]
FRONTEND_DIST_DIR = next((p for p in _frontend_candidates if p.is_dir()), None)

if FRONTEND_DIST_DIR:
    _assets_dir = FRONTEND_DIST_DIR / "assets"
    if _assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="frontend_assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa_frontend(request: Request, full_path: str):
        enforce_rate_limit(request, category="general")
        # Allow API routes and uploads to 404 cleanly without returning index.html
        clean_path = full_path.lstrip("/")
        if clean_path.startswith("api/") or clean_path.startswith("uploads/"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")

        # Only root / or index.html serves the single page app shell
        if clean_path in {"", "index.html"}:
            index_file = FRONTEND_DIST_DIR / "index.html"
            if index_file.is_file():
                response = FileResponse(index_file)
                response.headers["Cache-Control"] = "no-store"
                response.headers["Pragma"] = "no-cache"
                # The page is public. It carries no credential and never starts a session (UF-01).
                return response

        # Static file check (favicon.ico, logo images, robots.txt, assets/*, etc.)
        if clean_path:
            static_file = (FRONTEND_DIST_DIR / clean_path).resolve()
            try:
                # Ensure path traversal cannot escape FRONTEND_DIST_DIR
                if FRONTEND_DIST_DIR.resolve() in static_file.parents or static_file == FRONTEND_DIST_DIR.resolve():
                    if static_file.is_file() and not static_file.name.endswith(".html"):
                        return FileResponse(static_file)
            except Exception:
                pass

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found")

