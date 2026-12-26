# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import Annotated, Any, Optional

from dotenv import load_dotenv
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

from security_config import (
    ALL_SCOPES,
    ALLOWED_EXTENSIONS,
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_VIDEO_EXTENSIONS,
    DATA_DIR,
    GLOBAL_INFERENCE_MANAGER,
    GLOBAL_RATE_LIMITER,
    GLOBAL_STORAGE_MANAGER,
    INFERENCE_TIMEOUT_SECONDS_IMAGE,
    INFERENCE_TIMEOUT_SECONDS_VIDEO,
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
    read_report_atomic,
    sanitize_junction_name,
    save_report_atomic,
    secure_file_permissions,
    validate_image_file,
    validate_video_file,
    verify_api_token,
    verify_magic_bytes,
    verify_media_ticket,
    verify_token_scope,
)
from services.detection import (
    ModelUnavailableError,
    analyse_image,
    analyse_video,
    get_detection_status,
    warmup_model,
)
from services.video_tracker import (
    analyse_multi_directional_videos,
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

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)

@asynccontextmanager
async def lifespan(app: FastAPI):
    warmup_model(async_mode=True)
    yield


from services.vit_controller import control_network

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


# VIT campus simulation, embedded in the app as a same-origin frame at /vit-sim/
VIT_SIM_DIR = Path(__file__).resolve().parent.parent / "vit_sim"


def _build_vit_sim_csp() -> str:
    """Allow exactly the simulation's own inline scripts plus the CDNs it already uses."""
    import base64 as _b64
    import hashlib as _hl

    hashes = ""
    page = VIT_SIM_DIR / "index.html"
    if page.is_file():
        for body in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", page.read_text(encoding="utf-8"), re.S):
            hashes += f" 'sha256-{_b64.b64encode(_hl.sha256(body.encode('utf-8')).digest()).decode()}'"
    return (
        "default-src 'self'; "
        f"script-src 'self'{hashes} https://unpkg.com https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://unpkg.com https://fonts.googleapis.com; "
        "font-src 'self' data: https://fonts.gstatic.com; "
        "img-src 'self' data: blob: https://*.google.com https://server.arcgisonline.com https://tile.openstreetmap.org https://unpkg.com; "
        "media-src 'self' blob:; connect-src 'self' blob: data:; frame-ancestors 'self'"
    )


_VIT_SIM_CSP = _build_vit_sim_csp()


# 2. Security Headers & CSRF / Origin Validation Middleware (Finding 1 & 9)
@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # Host header validation for local server protection (R5 Part B)
    host_header = request.headers.get("host")
    if host_header:
        norm_host = host_header.strip().lower()
        if norm_host not in get_allowed_hosts():
            LOGGER.warning("Rejected request with unauthorized Host header: %s", host_header)
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"detail": "Bad Request: Invalid Host header."},
            )

    # Origin verification for state-changing requests if Origin header is present
    if request.method in {"POST", "PUT", "DELETE"}:
        origin = request.headers.get("origin")
        if origin:
            allowed = get_allowed_origins()
            if origin not in allowed:
                LOGGER.warning("Rejected request with unauthorized origin: %s", origin)
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "Forbidden: Request origin is not authorized."},
                )

    response = await call_next(request)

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
    if "Content-Security-Policy" not in response.headers:
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data: blob:; "
            "media-src 'self' blob:; "
            f"script-src 'self'{_INDEX_SCRIPT_CSP_HASHES}; "
            "style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; "
            "frame-src 'self' http://127.0.0.1:8765 http://localhost:8765; "
            "connect-src 'self'"
        )
    return response


# 3. Authentication & Scoped Authorization Dependencies (R1 & R2)
async def require_auth(
    request: Request,
    x_api_token: Annotated[Optional[str], Header()] = None,
    authorization: Annotated[Optional[str], Header()] = None,
) -> str:
    """
    Enforces per-install token authentication.
    Accepts credentials strictly via protected request headers:
      1. X-API-Token header
      2. Authorization: Bearer <token>
    Query-string token authentication is completely removed from API endpoints (R2).
    """
    candidate = x_api_token
    if not candidate and authorization:
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            candidate = parts[1]
    if not candidate and request.cookies.get("urban_flow_token"):
        candidate = request.cookies.get("urban_flow_token")

    if not candidate or not verify_api_token(candidate):
        LOGGER.warning("Authentication failure for %s %s from %s", request.method, request.url.path, request.client.host if request.client else "unknown")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Invalid or missing API token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return candidate


def require_scope(required_scope: str):
    """
    Enforces scoped authorization (R1).
    Validates that the presented token holds the required permission scope.
    """
    async def _check_scope(
        request: Request,
        token: Annotated[str, Depends(require_auth)],
    ) -> str:
        scopes = get_token_scopes(token)
        if required_scope not in scopes:
            LOGGER.warning("Token lacks required scope '%s' on %s", required_scope, request.url.path)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: Token lacks required scope '{required_scope}'.",
            )
        return token
    return _check_scope


# 4. Rate Limiting Helper (Finding 5)
def enforce_rate_limit(request: Request, category: str = "general") -> None:
    client_ip = request.client.host if request.client else "127.0.0.1"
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
async def _store_upload(file: UploadFile, allowed_suffixes: set[str]) -> tuple[Path, str]:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed_suffixes or suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type. Use: {', '.join(sorted(allowed_suffixes))}.",
        )

    # Generate unpredictable UUID filename
    filename = f"{uuid.uuid4().hex}{suffix}"
    destination = UPLOAD_DIR / filename
    temp_destination = UPLOAD_DIR / f".tmp_{filename}"

    # Reserve initial capacity under 500 MB storage budget (R4)
    reserved, res_id = GLOBAL_STORAGE_MANAGER.reserve(min(MAX_UPLOAD_SIZE_BYTES, 10 * 1024 * 1024))
    if not reserved:
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail="Storage quota exceeded (500 MB limit reached). Automatic cleanup was unable to free enough space.",
        )

    size = 0
    header_bytes = bytearray()
    base_usage = GLOBAL_STORAGE_MANAGER.calculate_usage()
    try:
        GLOBAL_STORAGE_MANAGER.mark_active(temp_destination)
        with temp_destination.open("wb") as output:
            while chunk := await file.read(64 * 1024):  # 64 KB chunks
                size += len(chunk)
                if size > MAX_UPLOAD_SIZE_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail="Upload exceeds the 100 MB limit.",
                    )
                if base_usage + size > MAX_STORAGE_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                        detail="Storage quota exceeded (500 MB limit reached).",
                    )
                if len(header_bytes) < 32:
                    header_bytes.extend(chunk[: 32 - len(header_bytes)])
                output.write(chunk)

        if size == 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The uploaded file is empty.")

        # Magic bytes verification
        if not verify_magic_bytes(bytes(header_bytes), suffix):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File content does not match expected format for {suffix}. Upload rejected.",
            )

        # Deep verification & dimension / duration bounding
        if suffix in ALLOWED_IMAGE_EXTENSIONS:
            try:
                validate_image_file(temp_destination)
            except ValueError as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
        elif suffix in ALLOWED_VIDEO_EXTENSIONS:
            try:
                validate_video_file(temp_destination)
            except ValueError as e:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

        # Atomically commit the validated upload file
        os.replace(temp_destination, destination)
    except Exception:
        temp_destination.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise
    finally:
        GLOBAL_STORAGE_MANAGER.unmark_active(temp_destination)
        GLOBAL_STORAGE_MANAGER.release(res_id)
        await file.close()

    return destination, filename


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


# 7. Secure Upload Serving Endpoint (R3, R2: Protected Media Serving)
@app.get("/uploads/{filename}")
async def serve_upload(
    filename: str,
    request: Request,
    x_api_token: Annotated[Optional[str], Header()] = None,
    authorization: Annotated[Optional[str], Header()] = None,
    ticket: Annotated[Optional[str], Query()] = None,
):
    """
    Secure static upload file server (R3).
    Requires either:
      1. Header authentication (X-API-Token or Bearer token) with read scope, or
      2. Short-lived HMAC media ticket via query parameter for safe web <img> rendering (R2).
    """
    enforce_rate_limit(request, category="general")
    # Strict filename format check first: only media extensions are eligible (R3)
    pattern = r"^[a-zA-Z0-9_-]+(\.(jpg|jpeg|png|mp4|avi))$"
    match = re.match(pattern, filename.lower())
    if not match:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")

    token = x_api_token
    if not token and authorization:
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1]
    if not token:
        token = request.cookies.get("urban_flow_token")

    has_auth = bool(token and verify_token_scope(token, SCOPE_READ))
    has_ticket = bool(ticket and verify_media_ticket(filename, ticket))

    if not has_auth and not has_ticket:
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
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


# 8. API Endpoints

@app.get("/api/health")
def health(
    request: Request,
    x_api_token: Annotated[Optional[str], Header()] = None,
    authorization: Annotated[Optional[str], Header()] = None,
) -> dict:
    """
    Health check endpoint (R3 & R4).
    Unauthenticated probes receive minimal status without disclosing internals.
    Authenticated requests receive complete diagnostics and safe storage metrics.
    """
    enforce_rate_limit(request, category="general")
    warmup_model(async_mode=True)
    token = x_api_token
    if not token and authorization:
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1]
    if not token and request.cookies.get("urban_flow_token"):
        token = request.cookies.get("urban_flow_token")

    if not token or not verify_api_token(token):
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
        "privacy_mode": "local_default",
        "storage": GLOBAL_STORAGE_MANAGER.get_status(),
    }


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
    auth_token: Annotated[str, Depends(require_scope(SCOPE_REPORTS_WRITE))],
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
    auth_token: Annotated[str, Depends(require_scope(SCOPE_REPORTS_WRITE))],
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
    enforce_rate_limit(request, category="inference")

    # Concurrency control (Finding 5)
    acquired = GLOBAL_INFERENCE_MANAGER.acquire(timeout=2.0)
    if not acquired:
        LOGGER.warning("Inference capacity exhausted; rejected request.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Inference capacity exhausted. Please retry in a few moments.",
        )

    path: Optional[Path] = None
    try:
        # Trigger storage cleanup routine safely (Finding 5)
        cleanup_storage(UPLOAD_DIR, REPORT_DIR)

        path, filename = await _store_upload(file, expected_suffixes)
        result = None

        # Local YOLO analysis (all processing stays on this device)
        if result is None:
            timeout_sec = INFERENCE_TIMEOUT_SECONDS_VIDEO if video else INFERENCE_TIMEOUT_SECONDS_IMAGE
            try:
                fn = analyse_video if video else analyse_image
                result = await asyncio.wait_for(
                    asyncio.to_thread(fn, path, UPLOAD_DIR),
                    timeout=timeout_sec,
                )
                result["analysis_provider"] = "local-yolo"
            except asyncio.TimeoutError:
                if path:
                    path.unlink(missing_ok=True)
                LOGGER.error("Inference timed out after %ds", timeout_sec)
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail=f"Inference timed out after {timeout_sec} seconds.",
                )
            except ModelUnavailableError as error:
                if path:
                    path.unlink(missing_ok=True)
                LOGGER.error("YOLO model unavailable: %s", error)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Local YOLO model is unavailable. Check model files.",
                ) from error
            except ValueError as error:
                if path:
                    path.unlink(missing_ok=True)
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
            except Exception as error:
                if path:
                    path.unlink(missing_ok=True)
                LOGGER.exception("Local inference processing error: %s", error)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Analysis failed due to an internal error. Please check server logs.",
                ) from error

        clean_jname = sanitize_junction_name(
            junction_name or Path(file.filename or "Uploaded junction").stem.replace("_", " ").title()
        )
        report = create_signal_plan(
            result["counts"],
            junction_name=clean_jname,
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
        return save_report_atomic(report, REPORT_DIR, source_channel="api")
    finally:
        GLOBAL_INFERENCE_MANAGER.release()


@app.post("/api/analyse-image")
async def analyse_image_endpoint(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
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
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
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
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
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
    enforce_rate_limit(request, category="inference")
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

    # Validate all video extensions upfront before any quota reservation or cleanup
    for d, upload_file in provided_files.items():
        suffix = Path(upload_file.filename or "").suffix.lower()
        if suffix not in ALLOWED_VIDEO_EXTENSIONS or suffix not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported video type '{suffix}' for {d}. Allowed: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}",
            )

    saved_paths: dict[str, Path] = {}
    temp_files: list[Path] = []
    total_size = 0
    reservation_id = None

    # Pre-reserve safe initial capacity (10 MB per video)
    init_reserve_bytes = min(MAX_STORAGE_BYTES, 10 * 1024 * 1024 * len(provided_files))
    init_reserved, reservation_id = GLOBAL_STORAGE_MANAGER.reserve(init_reserve_bytes)
    if not init_reserved:
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail="Storage quota exceeded (500 MB limit reached). Automatic cleanup was unable to free enough space.",
        )

    # Measure base usage after reservation cleanup has freed storage space
    base_usage = GLOBAL_STORAGE_MANAGER.calculate_usage()

    try:
        for d, upload_file in provided_files.items():
            suffix = Path(upload_file.filename or "").suffix.lower()

            dest_filename = f"{uuid.uuid4().hex}{suffix}"
            dest_path = UPLOAD_DIR / dest_filename
            temp_path = UPLOAD_DIR / f".tmp_{dest_filename}"
            temp_files.append(temp_path)
            GLOBAL_STORAGE_MANAGER.mark_active(temp_path)

            header = await upload_file.read(32)
            if not verify_magic_bytes(header, suffix):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"File content does not match expected format for {d}.",
                )

            await upload_file.seek(0)
            file_bytes = 0
            with temp_path.open("wb") as out:
                while chunk := await upload_file.read(65536):
                    file_bytes += len(chunk)
                    if file_bytes > MAX_VIDEO_UPLOAD_SIZE_BYTES:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=f"Video for {d} exceeds 150 MB limit.",
                        )
                    if base_usage + total_size + file_bytes > MAX_STORAGE_BYTES:
                        raise HTTPException(
                            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                            detail="Storage quota exceeded (500 MB limit reached).",
                        )
                    out.write(chunk)

            if file_bytes == 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Video for {d} is empty.",
                )

            # Deep video file validation (dimensions, decodability, duration, frame count)
            try:
                validate_video_file(temp_path)
            except ValueError as ve:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid video for {d}: {ve}",
                )

            temp_path.replace(dest_path)
            GLOBAL_STORAGE_MANAGER.unmark_active(temp_path)
            GLOBAL_STORAGE_MANAGER.mark_active(dest_path)
            total_size += file_bytes
            saved_paths[d] = dest_path

        # Release initial reservation; uploaded files are now committed on disk and tracked
        GLOBAL_STORAGE_MANAGER.release(reservation_id)
        reservation_id = None

        sanitized_name = sanitize_junction_name(junction_name or "Multi-Camera Junction")
        result = analyse_multi_directional_videos(
            saved_paths,
            UPLOAD_DIR,
            sample_fps=max(0.5, min(10.0, sample_fps)),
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
        cleanup_storage(UPLOAD_DIR, REPORT_DIR)
        return save_report_atomic(report, REPORT_DIR, source_channel="api")
    except HTTPException:
        for p in temp_files:
            if p and p.is_file():
                p.unlink(missing_ok=True)
            GLOBAL_STORAGE_MANAGER.unmark_active(p)
        for p in saved_paths.values():
            if p and p.is_file():
                p.unlink(missing_ok=True)
            GLOBAL_STORAGE_MANAGER.unmark_active(p)
        raise
    except Exception as exc:
        for p in temp_files:
            if p and p.is_file():
                p.unlink(missing_ok=True)
            GLOBAL_STORAGE_MANAGER.unmark_active(p)
        for p in saved_paths.values():
            if p and p.is_file():
                p.unlink(missing_ok=True)
            GLOBAL_STORAGE_MANAGER.unmark_active(p)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
    finally:
        for p in temp_files:
            if p and p.is_file():
                p.unlink(missing_ok=True)
            GLOBAL_STORAGE_MANAGER.unmark_active(p)
        for p in saved_paths.values():
            GLOBAL_STORAGE_MANAGER.unmark_active(p)
        if reservation_id:
            GLOBAL_STORAGE_MANAGER.release(reservation_id)


@app.get("/api/reports/{report_id}")
def get_report(
    report_id: str,
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
) -> dict:
    enforce_rate_limit(request, category="reports")
    if not report_id.isalnum():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid report ID.")
    report_path = REPORT_DIR / f"{report_id}.json"
    if not is_path_contained(REPORT_DIR, report_path):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    if not report_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    return read_report_atomic(report_path)


@app.put("/api/reports/{report_id}/cycle")
def update_report_cycle(
    report_id: str,
    payload: CycleUpdateInput,
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_REPORTS_WRITE))],
) -> dict:
    enforce_rate_limit(request, category="reports")
    if not report_id.isalnum():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid report ID.")
    report_path = REPORT_DIR / f"{report_id}.json"
    if not is_path_contained(REPORT_DIR, report_path):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    if not report_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")

    report = read_report_atomic(report_path)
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
def update_report_counts(
    report_id: str,
    payload: CountsInput,
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_REPORTS_WRITE))],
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
    report = read_report_atomic(report_path)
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
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
) -> dict:
    enforce_rate_limit(request, category="general")
    return {"directions": list(DIRECTIONS)}


class VitApproach(BaseModel):
    from_deg: float = Field(ge=0, le=360)
    vehicles: int = Field(ge=0, le=500)
    stopped: int = Field(ge=0, le=500)
    wait_seconds: float = Field(ge=0, le=100000)
    emergency: bool = False


class VitJunction(BaseModel):
    id: str = Field(pattern=r"^J\d{1,6}$")
    name: str = Field(min_length=1, max_length=100)
    current: int = Field(ge=0, le=7)
    elapsed: float = Field(ge=0, le=1000000)
    approaches: list[VitApproach] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def current_must_exist(self):
        if self.current >= len(self.approaches):
            raise ValueError("current must be the index of one of the approaches.")
        return self


class VitControlInput(BaseModel):
    junctions: list[VitJunction] = Field(min_length=1, max_length=64)


@app.post("/api/vit/control")
def vit_control(
    request: Request,
    payload: VitControlInput,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
) -> dict:
    """Decide the light of every junction in the VIT campus simulation from its live traffic."""
    enforce_rate_limit(request, category="vit_control")
    return {"commands": control_network([j.model_dump() for j in payload.junctions])}


if VIT_SIM_DIR.is_dir():
    app.mount("/vit-sim", StaticFiles(directory=str(VIT_SIM_DIR), html=True), name="vit_sim")


TRAFFIC_SIM_BASE = "http://127.0.0.1:8765"

# The corridor simulator is an optional add-on. Without its modules the rest of the app still
# runs and only the corridor endpoints answer 503.
try:
    from sim_bridge_client import SimBridgeClient
    from services.traffic_input import TrafficInputManager
    from services.corridor_runtime import CorridorRuntime

    SIM_BRIDGE_CLIENT = SimBridgeClient(base_url=TRAFFIC_SIM_BASE, timeout=1.5)
    GLOBAL_TRAFFIC_INPUT = TrafficInputManager()
    GLOBAL_CORRIDOR_RUNTIME = CorridorRuntime()
except ModuleNotFoundError as exc:
    if exc.name not in {"sim_bridge_client", "services.traffic_input", "services.corridor_runtime"}:
        raise
    LOGGER.warning("Corridor simulator add-on is not installed (%s missing).", exc.name)

    class _AddOnMissing:
        def __getattr__(self, name: str):
            raise HTTPException(status_code=503, detail="The corridor simulator add-on is not installed.")

    SIM_BRIDGE_CLIENT = GLOBAL_TRAFFIC_INPUT = GLOBAL_CORRIDOR_RUNTIME = _AddOnMissing()


def _proxy_sim_request(path: str, payload: dict | None = None) -> tuple[int, dict]:
    import json as _json
    import urllib.error as _urlerr
    import urllib.request as _urlreq

    url = f"{TRAFFIC_SIM_BASE}{path}"
    headers = {"Accept": "application/json", "Origin": TRAFFIC_SIM_BASE}
    data = None
    method = "GET"
    if payload is not None:
        method = "POST"
        data = _json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = _urlreq.Request(url, data=data, headers=headers, method=method)
    try:
        with _urlreq.urlopen(req, timeout=1.5) as resp:
            return resp.status, _json.loads(resp.read().decode("utf-8"))
    except _urlerr.HTTPError as he:
        try:
            body = _json.loads(he.read().decode("utf-8"))
        except Exception:
            body = {"ok": False, "msg": str(he)}
        return he.code, body
    except Exception:
        return 503, {"ok": False, "connected": False, "msg": "3D TrafficSimulator is not running on 127.0.0.1:8765"}


@app.get("/api/simulator/state")
async def get_simulator_state(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    code, body = _proxy_sim_request("/api/state")
    if code == 200:
        return {"connected": True, "state": body}
    return {"connected": False, "state": None, "msg": body.get("msg", "Offline")}


@app.post("/api/simulator/corridor")
async def sync_simulator_corridor(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Corridor payload must be an object")
    code, body = _proxy_sim_request("/api/corridor", payload)
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("msg", "Failed to configure simulator corridor"))
    return body


@app.post("/api/simulator/select_junction")
async def select_simulator_junction(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    if not isinstance(payload, dict) or not payload.get("int_id"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="int_id is required")
    code, body = _proxy_sim_request("/api/select_junction", {"int_id": str(payload["int_id"])})
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("msg", "Failed to select junction"))
    return body


@app.get("/api/v1/bridge/health")
async def bridge_health(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    _, body = SIM_BRIDGE_CLIENT.check_health()
    return body


@app.get("/api/v1/bridge/junctions")
async def bridge_junctions(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    code, body = SIM_BRIDGE_CLIENT.get_junction_states()
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("msg", "Failed to read junction states"))
    return body


@app.get("/api/v1/bridge/metrics")
async def bridge_metrics(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    code, body = SIM_BRIDGE_CLIENT.get_metrics()
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("msg", "Failed to read simulation metrics"))
    return body


@app.post("/api/v1/bridge/signal-decision")
async def bridge_signal_decision(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    code, body = SIM_BRIDGE_CLIENT.submit_signal_decision(payload)
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("msg", "Signal decision rejected"))
    return body


@app.post("/api/v1/bridge/platoon")
async def bridge_platoon_event(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    code, body = SIM_BRIDGE_CLIENT.send_platoon_event(payload)
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("msg", "Platoon event rejected"))
    return body


@app.post("/api/v1/bridge/emergency")
async def bridge_emergency_event(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    code, body = SIM_BRIDGE_CLIENT.send_emergency_event(payload)
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("msg", "Emergency event rejected"))
    return body


@app.post("/api/v1/bridge/control")
async def bridge_control(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Control payload must be an object")
    code, body = SIM_BRIDGE_CLIENT.control_simulation(str(payload.get("action", "")))
    if code >= 400:
        raise HTTPException(status_code=code, detail=body.get("msg", "Control request rejected"))
    return body


@app.get("/api/v1/traffic-input/status")
async def traffic_input_status(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    return GLOBAL_TRAFFIC_INPUT.get_source_status()


@app.post("/api/v1/traffic-input/source")
async def traffic_input_set_source(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    if not isinstance(payload, dict) or "source" not in payload:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="source is required ('camera' or 'simulation')")
    try:
        active = GLOBAL_TRAFFIC_INPUT.set_active_source(str(payload["source"]))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {"ok": True, "active_source": active}


@app.get("/api/v1/traffic-input/observations")
async def traffic_input_observations(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
    source: Optional[str] = Query(default=None),
    junction_id: Optional[str] = Query(default=None),
):
    enforce_rate_limit(request, category="general")
    target_src = (source or GLOBAL_TRAFFIC_INPUT.active_source).strip().lower()
    if target_src == "simulation":
        code, body = SIM_BRIDGE_CLIENT.get_junction_states(GLOBAL_TRAFFIC_INPUT.valid_junctions)
        if code == 200 and isinstance(body.get("junctions"), list):
            try:
                GLOBAL_TRAFFIC_INPUT.ingest_simulation_states(body["junctions"])
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    try:
        if junction_id:
            obs = GLOBAL_TRAFFIC_INPUT.get_junction_observations(junction_id, source=target_src)
            return {"active_source": GLOBAL_TRAFFIC_INPUT.active_source, "queried_source": target_src, "observation": obs}
        return GLOBAL_TRAFFIC_INPUT.get_all_observations(source=target_src)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.post("/api/v1/traffic-input/camera")
async def traffic_input_ingest_camera(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Payload must be an object")
    try:
        bundle = GLOBAL_TRAFFIC_INPUT.ingest_normalized_bundle(
            junction_id=str(payload.get("junction_id", "")),
            source="camera",
            approaches=payload.get("approaches"),
            timestamp=payload.get("timestamp"),
            observation_id=payload.get("observation_id"),
            expected_junction_id=payload.get("expected_junction_id"),
        )
        return {"ok": True, "observation": bundle}
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.get("/api/v1/corridor/dashboard-state")
async def corridor_dashboard_state(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_READ))],
):
    enforce_rate_limit(request, category="general")
    sim_code, sim_state = SIM_BRIDGE_CLIENT.get_state()
    sim_connected = sim_code == 200 and isinstance(sim_state, dict)

    if sim_connected and GLOBAL_TRAFFIC_INPUT.active_source == "simulation":
        j_code, j_body = SIM_BRIDGE_CLIENT.get_junction_states(GLOBAL_TRAFFIC_INPUT.valid_junctions)
        if j_code == 200 and isinstance(j_body.get("junctions"), list):
            try:
                GLOBAL_TRAFFIC_INPUT.ingest_simulation_states(j_body["junctions"])
            except ValueError as exc:
                LOGGER.warning("Skipping invalid simulation state snapshot: %s", exc)

    obs_all = GLOBAL_TRAFFIC_INPUT.get_all_observations()
    source_status = GLOBAL_TRAFFIC_INPUT.get_source_status()
    sim_signals = sim_state.get("signals") if sim_connected else None
    runtime_eval = GLOBAL_CORRIDOR_RUNTIME.evaluate(obs_all.get("junctions", {}), sim_signals=sim_signals)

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
        **runtime_eval,
    }


@app.post("/api/v1/corridor/control-mode")
async def corridor_set_control_mode(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    if not isinstance(payload, dict) or "mode" not in payload:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="mode is required")
    try:
        mode = GLOBAL_CORRIDOR_RUNTIME.set_control_mode(str(payload["mode"]))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # Sync simulator mode when connected (fixed vs coordinated)
    sim_mode = "fixed" if mode in ("fixed", "independent_adaptive") else "coordinated"
    SIM_BRIDGE_CLIENT._request("POST", "/api/signal_mode", {"mode": sim_mode})
    return {"ok": True, "control_mode": mode, "simulator_signal_mode": sim_mode}


@app.post("/api/v1/corridor/scenario")
async def corridor_select_scenario(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json()
    if not isinstance(payload, dict) or not payload.get("scenario"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="scenario is required")
    sc_id = str(payload["scenario"]).strip()
    GLOBAL_CORRIDOR_RUNTIME.scenario = sc_id
    code, body = SIM_BRIDGE_CLIENT._request("POST", "/api/scenario", {"scenario": sc_id})
    if code >= 400:
        return {"ok": False, "scenario": sc_id, "simulator_synced": False, "msg": body.get("msg", "Simulator offline")}
    return {"ok": True, "scenario": sc_id, "simulator_synced": True}


@app.post("/api/v1/corridor/emergency/simulate")
async def corridor_simulate_emergency(
    request: Request,
    auth_token: Annotated[str, Depends(require_scope(SCOPE_INFERENCE_WRITE))],
):
    enforce_rate_limit(request, category="general")
    payload = await request.json() if await request.body() else {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Payload must be an object")
    src = str(payload.get("source_junction", "INT_A"))
    route = payload.get("destination_route", ["INT_A", "INT_B", "INT_C"])
    app_dir = str(payload.get("approach", "NORTH")).upper()
    eta = float(payload.get("eta_seconds", 6.0))
    try:
        res = GLOBAL_CORRIDOR_RUNTIME.trigger_simulated_emergency(
            source_junction=src,
            destination_route=route,
            approach=app_dir,
            eta_seconds=eta,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    ev = dict(res["event"])
    ev["schema_version"] = "1.0.0"
    ev["message_id"] = f"sim_emg_{ev['emergency_id']}"
    sim_code, sim_body = SIM_BRIDGE_CLIENT.send_emergency_event(ev, GLOBAL_TRAFFIC_INPUT.valid_junctions)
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
                try:
                    token = get_or_create_api_token()
                    response.set_cookie(
                        key="urban_flow_token",
                        value=token,
                        httponly=True,
                        samesite="strict",
                        secure=False,
                        path="/",
                    )
                except Exception:
                    pass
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

