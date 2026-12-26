# Security Architecture & Controls — Urban Flow

## 1. Security Overview

Urban Flow implements a defense-in-depth security architecture covering scoped API authorization, origin isolation, path containment, verified on-device privacy controls, and disk quota enforcement.

| Domain | Control Area | Implementation |
|---|---|---|
| Authentication & Authorization (R1, R2) | Per-install token & scoped permission model | Constant-time token verification, scoped roles (`read`, `reports:write`, `inference:write`, `admin`), short-lived HMAC media tickets |
| Host & Origin Isolation (R5 Part B) | Strict Host header & explicit CORS origin validation | Approved Host allowlist (`127.0.0.1`, `localhost`), explicit CORS origins, state-changing CSRF origin checks |
| Electron Protocol Security | Strict filesystem containment on `app://` | Path normalization, traversal rejection, extension allowlists, portless custom scheme |
| Desktop Hardening (R2) | ContextBridge IPC, action allowlists & DPAPI encryption | Windows DPAPI token encryption at rest, isolated preload, no raw token retrieval IPC |
| Storage Quota & Upload Safety (R4, R6) | Enforced 500 MB storage cap & streaming uploads | Thread-safe `StorageManager` reservation, automated LRU eviction, chunked streaming uploads |
| Privacy Controls | Local-only processing | All image and video analysis runs on this device with local YOLOv8 weights; no media is transmitted to any cloud service |
| Model Integrity | SHA-256 model weight verification | Block unpinned PyTorch weights to prevent deserialization vulnerabilities |
| Worker Lifecycle (R6) | Process isolation & timeout cancellation | Cooperative request cancellation on IPC timeout, bounded memory processing |
| Launchers & Environments (R7) | Strict separation of production & development | Production execution never enables `--reload`; development launcher isolated |

---

## 2. API Authentication & Scoped Authorization (R1 & R2)

- **Cryptographic Generation**: A 256-bit URL-safe token (`secrets.token_urlsafe(32)`) is generated on initialization.
- **At-Rest Protection**: Persisted in `.urban_flow_token` using Windows Data Protection API (DPAPI) encryption (`CryptProtectData`) and restricted user filesystem permissions (`0o600`), or configured via `URBAN_FLOW_API_TOKEN`.
- **Scoped Authorization Model (R1)**:
  - `read`: Read reports, retrieve directions, and access non-sensitive endpoints.
  - `reports:write`: Calculate plans, run simulations, update cycle timings and vehicle counts.
  - `inference:write`: Submit images and videos for local vision analysis.
  - `admin`: Storage management, system diagnostics, and configuration.
  - Master token holds `ALL_SCOPES`. Derived tokens are cryptographically generated using HMAC-SHA256 (`generate_scoped_token`).
- **No Query-String Secrets (R2)**: Ordinary API endpoints reject tokens in URL query strings. Authentication is strictly accepted via `X-API-Token` header or `Authorization: Bearer <token>`.
- **Media Preview Tickets**: Web `<img>` previews use short-lived HMAC tickets (`generate_media_ticket`) valid for 5 minutes, eliminating master token exposure in URLs, browser history, or server access logs.
- **Timing Defense**: All token and ticket verifications use constant-time comparison (`secrets.compare_digest`).
- **Development Token & Server-Side Proxy Architecture (W-01)**:
  - In browser development mode (`npm run dev`), the Vite dev server proxies all relative API calls (`/api/*` and `/uploads/*`) to backend port 8000 and attaches the token server-side via `URBAN_FLOW_DEV_TOKEN` in Node.js.
  - `VITE_API_TOKEN` and `VITE_API_URL` are strictly omitted from frontend environment scripts, ensuring Vite never inlines or bakes master credentials into served client JavaScript bundles. Client code in `App.jsx` uses relative URLs and holds zero credentials.
  - **Loopback Threat Model**: The development token in local web dev mode is a loopback convenience designed to prevent unauthorized external cross-origin requests; it is not kept secret from other local processes operating with user privileges on the host machine.
  - **Production Desktop Guarantee**: In production desktop distribution (the primary application target), Electron operates without network ports over `app://urbanflow`, utilizing context-isolated IPC and DPAPI encryption at rest with no dev server or client bundle token exposure.
- **IPC Reader Worker Authentication (W-02)**:
  - In `backend/ipc_worker.py`, the background stdin `_reader()` thread enforces `verify_ipc_auth()` before processing any cancel requests, preventing unauthenticated task cancellations across both asynchronous reader threads and synchronous worker loops.

---

## 3. Host Header & Origin Isolation (R5 Part B)

- **Host Header Validation**: FastAPI middleware validates the `Host` header against an explicit allowlist:
  - `127.0.0.1:8000`, `localhost:8000` (Backend API)
  - `127.0.0.1:5174`, `localhost:5174` (Dev Frontend)
  - `127.0.0.1`, `localhost`, `testserver`
  - Unexpected or spoofed Host headers are rejected with `HTTP 400 Bad Request`.
- **No Wildcard CORS**: Wildcard `*` origins are strictly prohibited.
- **CSRF / Origin Check**: State-changing requests (`POST`, `PUT`, `DELETE`) with an `Origin` header are verified against approved origins; unapproved origins receive `HTTP 403 Forbidden`.

---

## 4. Electron Desktop Architecture & Preload Security (R2 & R6)

- **Portless Custom Protocol**: In desktop mode, the renderer communicates over `app://urbanflow/` without binding external network ports.
- **IPC Action Allowlist**: The main process validates IPC actions against an explicit set (`health`, `simulate`, `calculate-signal-plan`, `analyse-image`, `analyse-video`, `get-report`, `update-cycle`, `update-counts`, `cancel`).
- **No Raw Token in Renderer**: The renderer cannot retrieve the master API token via IPC (`get-api-token` is removed).
- **Navigation & Redirect Locking**: `will-navigate` and `will-redirect` listeners lock renderer navigation strictly to `app://urbanflow/`. External links open in default OS browser.
- **Ambient Permissions Blocked**: `setPermissionRequestHandler` and `setPermissionCheckHandler` deny all ambient hardware/device permission requests (camera, microphone, geolocation).

---

## 5. Storage Quota & File Upload Safety (R4 & R6)

- **500 MB Hard Storage Budget (R4)**: `GLOBAL_STORAGE_MANAGER` enforces an absolute 500 MB storage cap across uploads, generated reports, and database files.
- **Pre-Write Capacity Reservation**: Inbound uploads and reports reserve capacity before writing to disk. Requests exceeding available capacity trigger automated cleanup. If storage remains over quota, requests fail with `HTTP 507 Insufficient Storage`.
- **Automated Eviction**:
  1. Expired uploads (> 24h) and expired reports (> 72h) are deleted first.
  2. If storage still exceeds 500 MB, oldest eligible non-expired uploads are evicted.
  3. Active processing files are protected in `_active_files` and never deleted during cleanup.
- **Streaming Upload Processing (R6)**: File uploads are streamed in 64 KB chunks directly to disk. In-memory whole-file buffering (`arrayBuffer()`) is eliminated.
- **Decompression Bomb Protection**: Pillow `MAX_IMAGE_PIXELS` set to 16,777,216 pixels. Max image dimensions 4096 x 4096 px. Max video duration 60s, max 1800 frames.

---

## 6. Privacy & Local Processing

- **Local-Only**: Urban Flow operates entirely on this computer using local YOLOv8 weights. Uploaded images and videos are never transmitted to any cloud service, and the backend makes no outbound analysis requests.
- **Data at rest**: Uploads, annotated frames and reports stay under `backend/uploads/` and `backend/reports/` and are subject to the storage quota and retention rules above.

---

## 7. Rate Limiting & Concurrency Control

- **Sliding-Window Rate Limiter**: Multi-worker SQLite database in WAL mode with strict per-client limits:
  - Inference (`/api/analyse-*`): 10 req/min
  - Simulation (`/api/simulate`, `/api/calculate-signal-plan`): 30 req/min
  - Reports (`/api/reports/*`): 60 req/min
  - General (`/api/directions`, etc.): 120 req/min
  - Exceeding returns `HTTP 429 Too Many Requests` with `Retry-After`.
- **Concurrency Bounding**: Inference semaphore limits concurrent analyses to 2, preventing CPU starvation.
- **Request Cancellation (R6)**: Timed-out IPC requests send a cooperative `cancel` signal to the Python worker, which aborts processing and cleans up temporary files without state corruption.

---

## 8. Atomic Report Persistence

- Report updates use atomic file replacement (`tempfile.mkstemp` + `os.replace`) and concurrency locks, preventing race conditions or corrupted JSON files.
- Modification history records version numbers, timestamps, previous state, and modifying channel (`api` vs `ipc`).
- Report directories inherit strict restrictive filesystem permissions (`secure_file_permissions`).

---

## 9. Security Headers & Transport Security

FastAPI and Electron inject:
- `Content-Security-Policy`: Restricts scripts to trusted origins and allows inline styles for UI components.
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Cross-Origin-Opener-Policy: same-origin`
- `Cross-Origin-Resource-Policy: same-origin`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`

---

## 10. Production Launchers & Environment Isolation (R7)

- **Production Launcher (`run-backend.ps1`, `start.bat`)**:
  - Always executes in non-reload mode (`--no-server-header`, `--host 127.0.0.1`).
  - Command-line debug parameters and `--reload` flags are completely removed from production launchers.
- **Development Launcher (`run-backend-dev.ps1`)**:
  - Isolated dedicated script for local contributors. Requires explicit `URBAN_FLOW_ENV=development` confirmation.

---

## 11. Windows Executable Security & UAC Manifest Hardening (Issue 12)

- **Embedded Application Manifest (`app.manifest`)**:
  - `Urban Flow.exe` embeds an application manifest into PE resource `RT_MANIFEST` (ID 1) via the `/win32manifest:app.manifest` compiler flag in `build-launcher.bat`.
  - Declares `<requestedExecutionLevel level="asInvoker" uiAccess="false" />` under `<trustInfo>`.
  - In Windows, embedding `<trustInfo>` explicitly marks the binary as UAC-aware, instructing the Windows Application Information (`Appinfo`) service to disable legacy **Installer Detection Heuristics** (which otherwise prompt for elevation or block execution if filenames or metadata match installer keywords).
- **Target OS Compatibility**:
  - Declares `<supportedOS>` compatibility GUIDs for Windows 10/11, Windows 8.1, Windows 8, and Windows 7, preventing Windows Compatibility Shim engine from misclassifying or throttling the application.
- **Modern Desktop Settings**:
  - Declares `PerMonitorV2` DPI awareness, `longPathAware`, and `Microsoft.Windows.Common-Controls` 6.0.0.0 dependency.
- **PE Metadata Hygiene**:
  - Assembly attributes in `launcher.cs` strictly avoid trigger keywords (`setup`, `installer`, `patch`) in `AssemblyTitle`, `AssemblyProduct`, and `AssemblyDescription`.
- **Least-Privilege Process Hierarchy**:
  - Child processes (backend server, Electron UI) are launched without elevated verbs (`runas`), preserving least privilege and avoiding unexpected administrative elevation blocks.

---

## Hardening update (3 Dec 2026)

- **Non-ASCII token safety**: token and ticket checks now compare UTF-8 bytes (`safe_equals`), so a malformed token returns 401 instead of raising an error.
- **No-store caching**: every `/api/` response carries `Cache-Control: no-store`, so reports are never cached by a browser or proxy.
- **Strict CORS headers**: only `Content-Type`, `Authorization`, `X-API-Token` and `X-Request-ID` are allowed, instead of a wildcard.
- **Quiet errors**: unexpected internal errors return a generic message to the client; details stay in the server log.
- **Leaner production install**: test-only packages moved to `requirements-dev.txt`.
