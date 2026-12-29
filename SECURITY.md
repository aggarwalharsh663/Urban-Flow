# Security Architecture & Controls — Urban Flow

## 1. Security Overview

Urban Flow runs on one computer for one user. This document describes its protections: scoped API authorization, origin isolation, path containment, processing on the device, and disk quotas. They were checked by the project's own tests, not by an independent penetration test. Sections that end with "What stays" name the known gaps.

| Domain | Control Area | Implementation |
|---|---|---|
| Authentication & Authorization (R1, R2) | Per-install token, browser sessions & scoped permission model | Constant-time token verification, scoped roles (`read`, `reports:write`, `inference:write`, `admin`), short-lived HMAC media tickets |
| Host & Origin Isolation (R5 Part B) | Strict Host header & explicit CORS origin validation | Approved Host allowlist (`127.0.0.1`, `localhost`), explicit CORS origins, state-changing CSRF origin checks |
| Electron Protocol Security | Strict filesystem containment on `app://` | Path normalization, traversal rejection, extension allowlists, portless custom scheme |
| Desktop Hardening (R2) | ContextBridge IPC, action allowlists & DPAPI encryption | Windows DPAPI token encryption at rest (Windows only), isolated preload, no raw token retrieval IPC |
| Storage Quota & Upload Safety (R4, R6) | Enforced 500 MB storage cap & streaming uploads | Thread-safe `StorageManager` reservation, oldest files are deleted first, chunked streaming uploads |
| Privacy Controls | Local-only processing | All image and video analysis runs on this device with local YOLOv8 weights; no media is transmitted to any cloud service |
| Model Integrity | SHA-256 model weight verification | Block unpinned PyTorch weights to prevent deserialization vulnerabilities |
| Worker Lifecycle (R6) | Process isolation & timeout cancellation | Cooperative request cancellation on IPC timeout, bounded memory processing |
| Launchers & Environments (R7) | Strict separation of production & development | Production execution never enables `--reload`; development launcher isolated |

---

## 2. API Authentication & Scoped Authorization (R1 & R2)

- **Cryptographic Generation**: A 256-bit URL-safe token (`secrets.token_urlsafe(32)`) is generated on initialization.
- **At-Rest Protection**: Persisted in `.urban_flow_token` using Windows Data Protection API (DPAPI) encryption (`CryptProtectData`) and file permissions for the current user only. On macOS and Linux there is no encryption, only the permissions (`0o600`). The token can also come from `URBAN_FLOW_API_TOKEN`.
- **Scoped Authorization Model (R1)**:
  - `read`: Read reports, retrieve directions, and access non-sensitive endpoints.
  - `reports:write`: Calculate plans, run simulations, update cycle timings and vehicle counts.
  - `inference:write`: Submit images and videos for local vision analysis.
  - `admin`: Storage management, system diagnostics, and configuration.
  - Master token holds `ALL_SCOPES`. Tools that need less get a scoped token that ends by itself (section 20).
- **No Query-String Secrets (R2)**: Ordinary API endpoints reject tokens in URL query strings. Tools authenticate with the `X-API-Token` header or `Authorization: Bearer <token>`; browsers use a session (below). Tokens in cookies are refused.
- **Browser Sessions (UF-01)** (`backend/session_auth.py`):
  - **The master token never reaches a browser.** `GET /` is public, carries no credential and cannot start a session.
  - **Sign-in**: a launcher that can read the protected master token derives a launch code from it (HMAC-SHA256, valid 2 minutes, usable once) and opens `/#login=<code>`. The part after `#` is never sent in requests or logs. The page removes it and exchanges it at `POST /api/session/login`.
  - **Cookie**: `uf_session`, a random 256-bit id with `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api`. Uploads, scripts and pictures never receive it (FM-2); signed-in pages load their private pictures from `/api/uploads`.
  - **Proof**: cookies are sent to every port of `127.0.0.1`, so another local server can receive this one. It is useless alone: every request also needs the `X-UF-Session` header with a second secret from the sign-in answer. The page keeps it in `localStorage`, which is separate for each port. Only SHA-256 hashes of both are stored, in `data/sessions.sqlite3`.
  - **Uploads**: pictures and videos are fetched with that header and shown from memory (`Media.jsx`), and are never cached.
  - **Rights**: `read`, `reports:write`, `inference:write`. Never `admin`.
  - **Expiry**: 60 minutes without use, 12 hours at most. An open tab counts as use. Change with `URBAN_FLOW_SESSION_IDLE_SECONDS` and `URBAN_FLOW_SESSION_MAX_SECONDS`.
  - **Rotation**: the id is replaced at every sign-in and every 15 minutes of use (`URBAN_FLOW_SESSION_ROTATE_SECONDS`); the old id stops working 30 seconds later.
  - **Revocation**: **Sign out** in the header, `POST /api/session/revoke-all`, or `python backend/session_auth.py revoke-all`. Takes effect at once in every worker process.
  - **CSRF**: changes made with a session need an `Origin` from the allowlist, because `SameSite` does not separate ports of the same computer.
  - **Fail closed**: if session storage is unavailable, access is denied.
  - **Browsers without Secure cookies on `http://127.0.0.1`** (older Safari): `URBAN_FLOW_INSECURE_COOKIES=1`.
- **Replacing the master token**: `python backend/session_auth.py rotate-key` works while the app runs and ends all sessions. A token saved by a version affected by UF-01 is replaced automatically at the first start. A value from `URBAN_FLOW_API_TOKEN` is then blocked for good (its hash is kept in `.retired_api_tokens`) and the token file is used until you set a new value.
- **Leak detection**: if a browser still presents the current master token in the old `urban_flow_token` cookie, the token has leaked. It is replaced at once, without waiting for anyone.
- **Corridor simulator (port 8765, FH-1)**:
  - **One table** (`ENDPOINTS` in `simulator/main/game.py`) lists every endpoint with its right, input schema and size limit. One gate checks host, credentials, right and input, in this order, before any endpoint code runs. An address that is not in the table does not exist.
  - **Roles**: `viewer` (view), `operator` (view, control, files), `backend` (view, control, bridge; no files). A page gets its role from a signed one-time link (2 minutes, usable once), made by the launcher or by `POST /api/simulator/link`, which gives callers without write access only a viewer link. The page keeps its session token in its own tab and sends it in `X-UF-Sim-Session`; no cookie is used. The backend sends the bridge token.
  - **Headers are not proof**: `Origin` only blocks foreign web pages, `Referer` is ignored. `Host` must be `127.0.0.1` or `localhost` with the right port, or be listed in `URBANFLOW_SIM_ALLOWED_HOSTS`.
  - **Input**: strict schemas in `simulator/simulation/api_schemas.py`; unknown fields are refused.
  - **Recordings** (`clip_store.py`) are written only to `simulator/data/clips` (or `URBANFLOW_SIM_DATA_DIR`), under names the server chooses. Limits: 30 MB per side, 100 MB per request, 1 GB and 100 recordings in total, 500 MB free disk space. When a limit is reached, new recordings are refused. Recordings older than **30 days are deleted** when the next one is saved. Change with `URBANFLOW_SIM_CLIPS_MAX_MB`, `URBANFLOW_SIM_CLIPS_MAX_COUNT` and `URBANFLOW_SIM_CLIPS_KEEP_DAYS` (0 keeps them for ever).
  - **Answers** never contain folders, program paths or versions. Every error is `{"ok": false, "error": "<code>", "msg": "<text>"}`.
  - `python simulator/main/game.py --link [--role viewer]` prints another sign-in address.
- **What this cannot stop**: a program running under the same Windows account can read the protected token, the browser profile and the screen, just like the user. Keep Windows and its virus protection up to date, and run unknown programs under another account.
- **Media Preview Tickets**: `/uploads` also accepts a short-lived HMAC ticket for one file (`generate_media_ticket`, valid for 5 minutes). The app's own pages do not use it; they send the session header (see Uploads above). It is for tools that cannot send a header.
- **Timing Defense**: All token and ticket verifications use constant-time comparison (`secrets.compare_digest`).
- **Development Token & Server-Side Proxy Architecture (W-01)**:
  - In browser development mode, the Vite dev server proxies all relative API calls (`/api/*` and `/uploads/*`) to backend port 8000. The browser signs in with a session, as in the normal app. Only with `URBAN_FLOW_DEV_PROXY_AUTH=1` does `run-frontend.bat` give the proxy `URBAN_FLOW_DEV_TOKEN`, which it attaches server-side in Node.js.
  - `VITE_API_TOKEN` and `VITE_API_URL` are strictly omitted from frontend environment scripts, ensuring Vite never inlines or bakes master credentials into served client JavaScript bundles. Client code in `App.jsx` uses relative URLs and holds zero credentials.
  - **Loopback Threat Model**: With that option, everything on this computer that can reach port 5174 has full API access. The development token is a loopback convenience designed to prevent unauthorized external cross-origin requests; it is not kept secret from other local processes operating with user privileges on the host machine.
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
- **Named operations only (UF-02)**: `frontend/electron/ipc-contract.cjs` lists every operation a page may start, with its exact input. The preload exposes one function per operation; there is no generic call. Administrative actions (`cancel`) and analysis by file path are not available to pages.
- **One sender rule**: preload calls and `app://` requests are accepted only from the top frame of the main window on `app://urbanflow` (`ipc-guard.cjs`). Frames such as the simulator, other windows, workers and unknown senders are refused.
- **File access** (`safe-files.cjs`): pages can read only media in `backend/uploads` and the app's own files in `frontend/dist/client`, never through links or junctions. Uploads are saved only in `backend/uploads`, under random names, after checking size, extension and content. The engine also refuses to open any file outside that folder.
- **Tests**: in `frontend`, run `node --test test/ipc_security.test.mjs` and, with the simulator closed, `npx electron test/ipc_e2e.electron.cjs`.
- **No Raw Token in Renderer**: The renderer cannot retrieve the master API token via IPC (`get-api-token` is removed).
- **Navigation & Redirect Locking**: `will-navigate` and `will-redirect` listeners lock renderer navigation strictly to `app://urbanflow/`. External links open in default OS browser.
- **Ambient Permissions Blocked**: `setPermissionRequestHandler` and `setPermissionCheckHandler` deny all ambient hardware/device permission requests (camera, microphone, geolocation).

---

## 5. Storage Quota & File Upload Safety (R4 & R6)

- **500 MB Hard Storage Budget (R4)**: `GLOBAL_STORAGE_MANAGER` enforces an absolute 500 MB storage cap across uploads, generated reports, and database files.
- **Pre-Write Capacity Reservation**: Inbound uploads reserve capacity before writing to disk. Requests exceeding available capacity trigger automated cleanup. If storage remains over quota, requests fail with `HTTP 507 Insufficient Storage`.
- **Automated Eviction**:
  1. Expired uploads (> 24h) and expired reports (> 72h) are deleted first. Between 24 and 72 hours a report can therefore be there without its pictures.
  2. If storage still exceeds 500 MB, oldest eligible non-expired uploads are evicted.
  3. Active processing files are protected in `_active_files` and never deleted during cleanup.
- **Streaming Upload Processing (R6)**: File uploads are streamed in 64 KB chunks directly to disk. In-memory whole-file buffering (`arrayBuffer()`) is eliminated.
- **Decompression Bomb Protection**: Pillow `MAX_IMAGE_PIXELS` set to 16,777,216 pixels. Max image dimensions 4096 x 4096 px. Max video duration 120s, max 7200 frames.

---

## 6. Privacy & Local Processing

- **Local-Only**: Urban Flow operates entirely on this computer using local YOLOv8 weights. Uploaded images and videos are never transmitted to any cloud service, and the backend makes no outbound analysis requests.
- **Pages that use the internet**: the VIT live simulation (`/vit-sim`, in the web version and in the desktop app) loads map and satellite pictures from Google, Esri and OpenStreetMap. The desktop app may load fonts from Google. These servers see the address of the computer and which map section is shown, never uploads, counts or tokens.
- **Data at rest**: Uploads, annotated frames and reports stay under `backend/uploads/` and `backend/reports/` and are subject to the storage quota and retention rules above.

---

## 7. Rate Limiting & Concurrency Control

- **Sliding-Window Rate Limiter**: Multi-worker SQLite database in WAL mode with strict per-client limits:
  - Inference (`/api/analyse-*`): 10 req/min
  - Simulation (`/api/simulate`, `/api/calculate-signal-plan`): 30 req/min
  - Reports (`/api/reports/*`): 60 req/min
  - General (`/api/directions`, etc.): 120 req/min
  - Requests without valid credentials: 30 req/min, then `HTTP 429` instead of `401`. A valid token or session is never held up by this, so wrong tokens from the same computer or office cannot lock out a user. The simulator allows 30 such requests in 5 s.
  - Exceeding returns `HTTP 429 Too Many Requests` with `Retry-After`.
- **Who is counted (UF-09)**: the address of the network connection. `X-Forwarded-For` is ignored, because every client can write into it.
  - Every start command switches off uvicorn's own trust in that header (`--no-proxy-headers`, `proxy_headers=False`). uvicorn otherwise trusts it from `127.0.0.1`. If somebody starts the backend without the switch, all requests with a forwarded address share one limit instead of getting a new one each.
  - **Behind a reverse proxy**: set `URBANFLOW_TRUSTED_PROXIES` to the proxy's address or network, for example `10.0.0.5` or `10.0.0.0/28,fd00::/64`, and keep `--no-proxy-headers`. The proxy must add the client's address to `X-Forwarded-For` (nginx: `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`). Clients must not be able to reach port 8000 past the proxy.
  - If the proxy runs on the same computer (`127.0.0.1`), every local program can pretend to be the proxy. Use this only if no strangers can run programs there.
  - Without this setting, all users behind a proxy share one limit. An invalid value is reported in the log and trusts no proxy. `*` and `0.0.0.0/0` are not accepted.
  - An IPv6 client is counted by its /64 network.
- **Bounded analysis jobs (UF-03)** (`backend/services/analysis_jobs.py`): every picture and video endpoint runs its work as a job.
  - 2 jobs run at the same time, 4 more wait up to 10 s, further requests get `HTTP 429` with `Retry-After`. Nothing is skipped silently.
  - Time limits: picture 45 s, video 300 s, up to four videos 580 s (`HTTP 504`). A closed connection stops the job too.
  - A job keeps its slot until its thread has really ended, or until it is given up (section 19), and it deletes its files unless the whole request succeeds.
  - Settings (environment or `backend/.env`): `URBANFLOW_MAX_CONCURRENT_JOBS`, `URBANFLOW_MAX_QUEUED_JOBS`, `URBANFLOW_QUEUE_WAIT_SECONDS`, `URBANFLOW_IMAGE_TIMEOUT_SECONDS`, `URBANFLOW_VIDEO_TIMEOUT_SECONDS`, `URBANFLOW_MULTI_VIDEO_TIMEOUT_SECONDS`. An invalid value is reported in the log and the default is used. The same holds for the fine tuning of the vehicle count (FL-2); `backend/.env.example` lists those settings and their ranges.
  - Python cannot stop a thread that hangs inside a video library. Section 19 says what happens then.
- **Error answers (UF-03)**: an analysis error has a general text, a `code` and, for server problems, an `error_id`. Only messages raised as `InvalidMediaError` or `AnalysisError` reach the user. The full error is in `backend/logs/backend-errors.log` under the same number (current user only, tokens and passwords removed, 4 files of 2 MB at most).
- **Request Cancellation (R6)**: Timed-out IPC requests send a cooperative `cancel` signal to the Python worker, which aborts processing and cleans up temporary files without state corruption.

---

## 8. Atomic Report Persistence

- Report updates use atomic file replacement (`tempfile.mkstemp` + `os.replace`) and concurrency locks, preventing race conditions or corrupted JSON files.
- Modification history records version numbers, timestamps, previous state, and modifying channel (`api` vs `ipc`).
- Reports have the permissions of the program folder. Unlike the upload folder, they are not limited to the current user.

---

## 9. Security Headers & Transport Security

FastAPI and Electron inject:
- `Content-Security-Policy` (FM-1): Every page runs only its own scripts. Inline scripts are allowed one by one through a hash, also in the desktop app. Plugins, another base address, and forms that leave the page are refused. Inline styles are allowed, because the pages use them in many places.
  - The VIT simulation loads no script, style or font from the internet (VM-3). Its libraries are in `vit_sim/vendor`, each in one fixed version whose hash is in `backend/tests/test_vm1_vm2_vm3.py`. Only map pictures come from Google, Esri and OpenStreetMap, limited to their map folders. A browser cannot check a hash for pictures, but a picture cannot run anything. Without internet the page runs without them.
  - The corridor map of the app may not load pictures from OpenStreetMap, because they would tell its servers where the junctions are. It uses its own offline map instead. The frame with the corridor simulator accepts only `http://127.0.0.1:8765` and may not leave its frame, open windows or send forms. It keeps its own origin, which its sign-in needs (FM-1).
  - The VIT simulation runs in a sandbox with an origin of its own. It cannot read the page around it, the session or any answer of the API. Its own files in `/vit-sim` are public, so it may read those (`Access-Control-Allow-Origin: null`). Messages between both pages are accepted only from the other page. The app uses only complete messages with known fields; the simulation ignores unknown commands, junctions and cameras (VM-1).
  - Names in the tooltips of the corridor map are shown as text, never as HTML (FM-4). This does not depend on the policy.
  - The app page also asks for two fonts from Google. In a browser the policy refuses them and the page uses fonts of the computer. The desktop app may load them.
  - The page of the corridor simulator (port 8765) loads nothing from the internet.
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY` (`SAMEORIGIN` for `/vit-sim`, which the app shows in a frame)
- `Cross-Origin-Opener-Policy: same-origin`
- `Cross-Origin-Resource-Policy: same-origin`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`

---

### Which part may do what (CM-1)

| Part | Origin | How it talks to the app | Sign-in | What it may do | What holds it in |
|---|---|---|---|---|---|
| App page | `http://127.0.0.1:8000` or `app://urbanflow` | `/api/` | Session cookie and `X-UF-Session` | Everything the user may do | CSP without foreign scripts, `frame-ancestors 'none'` |
| VIT campus simulation | None (`null`, sandbox) | `postMessage` only | None, it holds no secret | Report its own traffic and receive signal plans for its own junctions | Sandbox without `allow-same-origin`, in the frame and in the server's header, so also in a window of its own. The app checks the sender and every field |
| Corridor simulator page | `http://127.0.0.1:8765` | Not at all, only to its own server | One-time sign-in code, then `X-UF-Sim-Session` | Control the simulator, according to the role | Another origin, and a sandbox. It cannot send `X-UF-Session`, and the app listens to no message from it |
| Backend to corridor simulator | - | HTTP on this computer | Bridge key | The listed operations | See "From the backend to the simulator" |

Cookies ignore the port, so the browser also sends the app's session cookie to the simulator's server on `127.0.0.1:8765`. The cookie alone cannot change anything: that needs the `X-UF-Session` secret, which only the app page has.

## 10. Production Launchers & Environment Isolation (R7)

- **Production Launcher (`run-backend.ps1`, `start.bat`)**:
  - Always executes in non-reload mode on `127.0.0.1`. `run-backend.ps1` also hides the server header.
  - Command-line debug parameters and `--reload` flags are completely removed from production launchers.
- **Development Launcher (`run-backend-dev.ps1`)**:
  - Separate script for local contributors. It shows a warning unless `URBAN_FLOW_ENV=development` is set, but does not ask.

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

## 12. Release Packaging (UF-04)

`release_packaging.py` decides which files may leave the developer's computer. The installer payload (`build_setup_exe.py`), the standalone ZIP (`make_standalone_zip.py`) and `Copy To Desktop.bat` all use it.

- **Allowlist**: a file is packaged only if a rule names its place and type. An unknown file stays out.
- **Credential files stop the build**: environment files, private keys, certificates, tokens and password files, at every folder level, also with capital letters, encoded names or an extra ending. The app's own local settings (`backend/.env`, `frontend/.env`, `frontend/.env.local`, `backend/.urban_flow_token`, `backend/.retired_api_tokens`) are left out with a message. `--strict`, used by CI, refuses them too.
- **Contents are searched** for private keys, service keys, passwords written in code, and the real tokens of the computer that builds. Messages name the file and the kind of secret, never the value.
- **Links and unsafe paths** are refused.
- **Final check**: the finished archive is opened again and every name, hash and content is checked before it gets its real name. A finding deletes it, and no installer is built. An existing payload is checked before it is used again.
- **Old page builds**: only script and style files that the current `index.html` can load are packaged. Files of earlier builds in `frontend/dist/client/assets` stay out, because they are old code without later fixes. A new build deletes them.
- **Manifest**: `release-manifest.json` in each archive lists every file with its size and SHA-256.

New kind of file in the project? `python release_packaging.py check` names it. Add it to the release list or to `NOT_RELEASED`.

**Settings for production are never bundled.** Give them to the installed app as environment variables, or in a `backend/.env` made on the target computer from `backend/.env.example`. The API token and the bridge token are created on first start.

## 13. Windows code signing (UF-07)

| | Development build | Production release |
|---|---|---|
| Command | `python build_setup_exe.py --rebuild-zip` | the same with `--production` |
| Certificate | not needed | needed. Without it the build stops before anything is made |
| Signed files | none | `Urban Flow Setup.exe`, `Urban Flow.exe`, `updater.exe` |
| Marked as | `DEVELOPMENT BUILD, NOT SIGNED` in the log, `"signed": false` in `*.signing.json`, `UNSIGNED-Development` in GitHub Actions | `"signed": true` with publisher and SHA-256 of each file, `Signed-Release` in GitHub Actions |
| Give it to customers | no | yes |

`windows_signing.py` signs with SHA-256 and an RFC 3161 timestamp. It then checks every file again: valid, from a public certificate authority, from the expected publisher, SHA-256, with a timestamp. The finished ZIP files are opened and checked too. A self-signed certificate is refused, also on a computer that was told to trust it. A version tag (`v*`) always makes a production release in GitHub Actions, so a tag without a certificate fails.

### What is needed from outside

1. **A code signing certificate from a public certificate authority**, in the name of the company (OV or EV). The authority checks the identity of the company first. A self-signed certificate, such as `.urban_flow/legal/HarshAggarwal.cer`, gives no trust on other computers.
2. **A place for its private key.** Public authorities now deliver the key on a USB token or in a cloud service, not as a file. Both show the certificate in the Windows certificate store. A PFX file is only for older or special certificates.
3. **`signtool.exe`** from the Windows SDK. GitHub's Windows computers have it.

Microsoft's own service (Azure Artifact Signing) did not offer public certificates for companies in India in December 2026.

### Settings for maintainers

Environment variables only. Never write them into a file of this project.

| Name | Meaning |
|---|---|
| `URBAN_FLOW_SIGN_PUBLISHER` | name (CN) in the certificate, exactly |
| `URBAN_FLOW_SIGN_THUMBPRINT` | thumbprint of the certificate in the Windows store (USB token, cloud key). Preferred |
| `URBAN_FLOW_SIGN_PFX_BASE64`, `URBAN_FLOW_SIGN_PFX_PASSWORD` | instead of the thumbprint: a PFX file, base64 encoded, and its password |
| `URBAN_FLOW_SIGN_TIMESTAMP_URL` | optional, another timestamp service |
| `URBAN_FLOW_SIGNTOOL` | optional, path of `signtool.exe` |

- **On your own computer**: connect the token, set the publisher and the thumbprint in the terminal, run `python windows_signing.py preflight`, then the two build scripts with `--production`.
- **In GitHub Actions**: *Settings > Secrets and variables > Actions*. `URBAN_FLOW_SIGN_PUBLISHER` is a variable, the two PFX settings are secrets. The workflow passes them only to the steps of a production run that sign. For a cloud key, add the provider's setup step, its secrets and `URBAN_FLOW_SIGN_THUMBPRINT` to the workflow. A USB token does not work there, so sign on your own computer.
- The PFX password is never on a command line or in a log. The certificate is removed from the store after signing. The packaging check searches every packaged file for both values.
- **If a key may have been stolen**: ask the certificate authority to revoke the certificate at once, then remove the secrets.

### Checking a release

```powershell
python windows_signing.py verify "Urban Flow Setup.exe"
```

Customers can check it in the file's *Properties > Digital Signatures*.

### Mark-of-the-Web, SmartScreen and Smart App Control

- Windows marks downloaded files (Mark-of-the-Web). Urban Flow does not remove this mark. Earlier versions did, in the launcher, installer, updater and build scripts.
- Do not ask customers to turn off a protection or to ignore a warning. If Windows blocks an official download, check its signature and tell the maintainers.
- **A signature is needed, but it does not remove every warning.** SmartScreen can show a warning for a new signed program until enough people have installed it. EV certificates no longer skip this.
- Smart App Control also checks the programs inside the app. Some Python packages contain unsigned files of other publishers. The check of a production release counts them and says so. Test each release on a computer with Smart App Control on.
- The standalone ZIP contains scripts (`.bat`, `.vbs`), which cannot carry the publisher's signature like a program does. Give customers the signed installer.

## 14. Signed updates (UF-08)

`updater.exe` installs an update package only if it is signed with the update key of Urban Flow. It does not download anything itself. A package comes as a file: `updater.exe UrbanFlow-Update.zip`, or drop the file on `Apply-Update.bat`. A package that is built into an updater goes through the same checks.

**Checks, in this order. The first one that fails stops the update, and nothing in the installation has been touched:**

1. The package has exactly three parts: manifest, signature and payload.
2. The RSA signature (3072 bit, SHA-256) of the manifest fits the public key **inside the installed updater**. A key in the package is not used.
3. The version is higher than the installed one (`frontend/package.json`), so an old, vulnerable version cannot come back.
4. Size and SHA-256 of the payload, and later of every single file, are those in the signed manifest.
5. Only known program folders and file types. No hidden files, tokens, settings, user data, bundled Python, links, unsafe paths, second entries or unlisted files.

**Installing**: the files are unpacked into a new folder inside the installation and checked there. Then Urban Flow is closed and the files are exchanged one by one. The old ones are kept until the end. If a step fails, the old version is put back. After a power cut, the next start of the updater does this.

### The update key

- The owner of the releases makes it once: `python update_packaging.py keygen E:\safe-place\urban-flow-update.key`. The private key stays outside the project. Anyone who has it can send software to all customers. Keep it offline, with a second copy.
- Commit `update_public_key.xml` and build `updater.exe` and the installer again (`build-launcher.bat`, then `build_setup_exe.py`). **Without this file, the updater refuses every update.**
- Installations made before UF-08 have an updater without a key. They need the new installer once.
- To change the key, send an update signed with the old key that contains an `updater.exe` with the new one. If the old key was stolen, use a new installer instead.

### Making an update

1. Raise `version` in `frontend/package.json`.
2. `$env:URBAN_FLOW_UPDATE_KEY_FILE = "E:\safe-place\urban-flow-update.key"`
3. `python update_packaging.py build UrbanFlow-Update.zip --production` (without `--production` the programs in it have no Windows signature, see section 13)

A new Python, new Python packages or new programs of others need the full installer.

## 15. Requests from other web pages (UF-10)

A browser adds cookies by itself, also when another web page sends the request. So a cookie alone never changes anything. A changing request (everything except `GET`, `HEAD`, `OPTIONS`) with a session needs **all** of these:

1. **The session cookie**: random, `HttpOnly`, `Secure`, `SameSite=Strict`, no `Domain`, at most 12 hours, 1 hour without use.
2. **The secret of this sign-in** in the header `X-UF-Session`. This is the CSRF token. The server makes it (256 random bits), stores only its hash and binds it to the session. Pages of other origins cannot read it, and CORS does not let them send this header. It is no use without the cookie, which JavaScript cannot read.
3. **An own page as the source**: every `Origin` header is on the list (`ALLOWED_ORIGINS`), and `Sec-Fetch-Site`, if the browser sends it, is `same-origin`. If both are missing, the request is refused. Another program on a listed development port is refused too.

The source is checked in one place before any endpoint runs, so a new endpoint cannot forget it. `test_uf10_csrf.py` goes through every changing endpoint. Tools that send a token header do not use cookies; for them only a foreign `Origin` is refused.

## 16. From the backend to the simulator (FH-2)

`backend/sim_bridge_client.py` is the only way. `OPERATIONS` lists the 12 things it can do, each with its right. A caller never chooses an address.

- **Who is calling**: the bridge token, which stays on the server. No `Origin` header is made up, and no header of the browser is passed on. No redirects, no proxy.
- **What is sent**: `backend/sim_requests.py` has a strict schema for each request. Unknown fields, wrong types, invalid JSON and other content types are refused, and so is everything above 64 KB. Rights are checked before the body is read. The simulator checks it all again (FH-1).
- **What comes back**: at most 4 MB, only a JSON object. Otherwise the answer is `502`. Explanations with paths or line breaks are replaced. If the simulator refuses the backend's key, the browser gets `502`, not `401`.
- **Time**: 1.5 seconds to connect and for each wait, 4.5 seconds for everything. Calls run in worker threads, at most 8 at once, so a slow simulator does not stop the rest of the backend.
- **The key** (FL-3): `%LOCALAPPDATA%\UrbanFlow\.bridge_token`, or `URBANFLOW_BRIDGE_TOKEN`. The file is made private before the key is written into it, and a key that cannot be protected is not used. If the key cannot be read or saved, the backend starts without the simulator, answers `503` for it and tries again every 10 seconds. `python session_auth.py rotate-simulator-key` replaces a damaged file. The simulator itself does not start without a key, because nobody could use it.
- **The corridor** (FM-3) moves on every 2 seconds and with each `POST`. `GET` requests only read it. A snapshot with one invalid junction is refused as a whole. After 35 seconds of priority for an emergency vehicle, a junction has normal signals for at least 20 seconds. The history gets an entry when the priority changes, not at every step.

## 17. Resource limits (UF-11)

FastAPI receives a whole body, and stores uploads in the temporary folder, before the checks of an endpoint run. `backend/request_limits.py` therefore stands in front of every route:

| Limit | Value | Answer |
| --- | --- | --- |
| JSON message | 256 KB (simulator messages 64 KB) in 30 s | `413`, `408` |
| Picture or one video | 100 MB in 10 min, no pause over 30 s | `413`, `408` |
| Picture of a junction camera | 8 MB, 300 checks and 20 counts per minute | `413`, `429` |
| Four videos | 150 MB each, together no more than the storage of the app (500 MB) | `413` |
| Uploads being received, waiting or analysed | running + waiting jobs (2 + 4) | `429` |
| Uploads per client | 10 per minute, counted before the upload is received | `429` |
| Same files with the same settings at the same time | 1 | `409` |
| Free disk space that uploads must leave | 200 MB | `507` |
| Uploads, reports and stored results | 500 MB, 500 reports | `507`, or the oldest go first |

- The sign-in and the right are checked before an upload is received. Nothing is stored for a stranger.
- After a refusal the rest of the body is thrown away for up to 3 s, because the client would otherwise lose the answer. This needs no memory and no disk space.
- The same video analysed again (separate videos of an approach) is answered from `.analysis_cache`. It is found by its content and all settings. The entries count as storage, are not used or kept for more than 24 hours, and go first if space is needed. Being used does not make an entry live longer. Other files in the folder are never touched, and a folder that is a link is not used (FM-2).
- A cleanup runs at the start and every 30 minutes. Used space and request counts are read from the disk, so they survive a restart. Places of jobs end with the process.
- The desktop app uses the same time limits and the same length of the queue.
- The settings are listed in section 7 and in `backend/.env.example`. An invalid value never switches a limit off.

## 18. Temporary files (UF-12)

- Names are random and never contain the name the user gave. Files are created only if nothing with that name exists, and complete files appear in one step.
- The upload folder is readable for the current user only. Unfinished files cannot be requested.
- A failed or stopped job deletes its files. Unfinished files of a crashed run (`.tmp_*`, `staging_*.tmp`, `tmp_*`) are deleted when nobody has written to them for 15 minutes.
- The cleanup does not touch the video and the pictures of a running job, also if the job belongs to another program that uses the same folder: a job keeps its videos open until it ends.
- A storage folder that is a link or junction is not cleaned up, so nothing outside the folders of the app can be deleted. To use another disk, set `URBAN_FLOW_DATA_DIR` instead.

## 19. Timeouts and threads (UF-13)

Python cannot kill a thread. Until now a call that hung inside a video library kept its place, and the detection model, until a restart; and a running analysis kept a stopped server alive.

- **Time limits**: 45 s for a picture, 300 s for a video, 580 s for four videos (settings in section 7). The analysis checks between its steps whether it must stop, and now also while it waits for the model.
- **Hanging jobs**: a job whose thread has not ended 60 s after it was stopped is given up. Its place is free again. If it was using the detection model, that is loaded again, and waiting jobs go on with the new one. Its files stay until the thread ends or, after a restart, until the normal cleanup.
- **Limit**: only as many jobs can be given up as may run at once (2). Then the next ones keep their places, and if all are blocked, requests get `503` `analysis_stuck` with the advice to restart. `GET /api/health` shows `overdue` and `given_up`.
- **Threads**: one for each running analysis, at most four more for the videos of an approach. None of them can keep the program alive.
- **Closing the server**: running analyses are stopped by the signal itself, waiting ones get `503` `shutting_down`. They have 10 s to delete their files.
- **Desktop app**: the same rules. If the app closes or crashes, its worker stops the analysis and does not start the waiting ones.
- **Corridor simulator**: at most 64 connections at once.

What stays: a thread that really hangs uses its memory until the program ends.

## 20. Tokens (UF-14)

| Secret | Valid | Ends early |
| --- | --- | --- |
| Master token | until it is replaced | `python backend/session_auth.py rotate-key` |
| Scoped token | 24 hours, or what you choose (1 minute to 90 days) | `revoke-token`, or a new master token |
| Browser session | 60 minutes without use, at most 12 hours | sign out, `revoke-all`, or a new master token |
| Launch code | 2 minutes, once | |
| Media ticket | 5 minutes, one file | a new master token |
| Desktop app and its worker | until the app closes | |
| Key of the corridor simulator | until it is replaced | `rotate-simulator-key`, then restart both programs |

- **Scoped tokens** were the same for ever: no end, and no way to block one alone. Now each has a random part, an end and a 256-bit signature. **Tokens of earlier versions (`uf_...`) no longer work.** Make a new one with `python backend/session_auth.py create-token --scope read --hours 8`. `revoke-token` reads the token from the input, so it does not appear in the command history. Only its hash is stored, in `.retired_api_tokens`. If that file cannot be read, scoped tokens are refused.
- **`URBAN_FLOW_API_TOKEN`** and the secret of the desktop worker need at least 32 characters, 10 of them different. A weaker value is ignored, with a message in the log, and the generated token is used.
- **A busy token file** (virus scanner, backup) is read again for a second. Before, the master token was replaced at once, which ended all sessions.
- **One place**: the worker of the desktop app accepts its token only in the message itself, not in the part that the page fills.
- **Log**: launch codes, scoped tokens and simulator links are removed.

## 21. The app:// address of the desktop app (UF-15)

The window of the desktop app loads everything from `app://urbanflow/`. Which page may ask at all is decided before (UF-02). The handler itself now has these rules:

- **Address**: exactly `app://urbanflow`, without port or user name. Everything else gets `403`.
- **Method**: files and pages can only be read (`GET`, `HEAD`), otherwise `405`. Only `/api/` accepts changes.
- **Files**: only allowed file types in the page folder and the upload folder. The real place on the disk is checked, so a link or junction does not lead out of the folder.
- **Missing or refused files** get `404`. Before, they got the start page with `200`, which hid refused requests and gave HTML in place of a missing script. Only addresses of pages (letters, digits, `_`, `-` and `/`) show the start page.

Tests: `node --test test/app_protocol.test.mjs` in `frontend`, and in a real window `npx electron test/ipc_e2e.electron.cjs`.

## 22. The Windows installer (UF-16)

- **Folder**: a new or empty folder, or one with Urban Flow in it. Drives, network folders, links and folders with other files are refused, because the installer could overwrite files there.
- **Permissions**: in a folder such as `C:\Urban Flow`, Windows lets every user of the computer change the programs that others start. The installer then leaves writing to the installing user, administrators and Windows. If the drive has no permissions (USB stick), it refuses. The suggested folder is private already and is not changed. The installer needs no administrator rights.
- **Checksum**: `build_setup_exe.py` puts the SHA-256 of the payload into the installer. A damaged or exchanged payload is refused. This does not replace the signature (section 13): who can change the whole installer can change the checksum too.
- **Order**: everything is checked before a program is closed or a file is written.
- **Running programs**: only those in the installation folder are closed, also by the updater. Before, any program with "Urban Flow" in its path was closed.
- **Failures**: if a file cannot be replaced, the installation stops with an error. Before, it reported success and left a mix of old and new code.

What stays: there is no uninstaller. To remove Urban Flow, delete its folder and shortcuts. Files that a new version no longer has stay in the folder. If other users could write into a folder before the upgrade, files they added stay there too: use a new folder then. Windows can load a DLL that lies next to a downloaded program, so start the installer from a folder without unknown files.

## 23. Launchers (UF-17)

- **Folder names are never code**: batch files give the folder to PowerShell and Python as a value or as a relative path. Before, a folder name with an apostrophe could run as a command in the shortcut scripts.
- **Microsoft Edge** gets the one-time sign-in code, so it is started only from the program folder that Windows names in the registry. `PATH`, the current folder and environment variables do not count. Without Edge, the default browser opens.
- **Child programs** get no settings that load other code (`PYTHONPATH`, `NODE_OPTIONS`, `ELECTRON_RUN_AS_NODE` and similar), and only the tokens they need (`child_env` in `launch_app.py`). A new secret that the backend needs from the environment must be named there.
- **`Urban Flow.exe`** passes no arguments to Electron and offers only an installer from its own folder, never one from Downloads.
- **Model launchers**: `urbanflow_junction.pt` is pinned in `security_config.py`. The launchers' settings end with them and do not stay in the window.
- **Choosing and checking a model** (CM-4): only the settings of the program choose the model, never a request. A model named in `YOLO_MODEL_PATH` may be in any folder, because its content decides: the SHA-256 must be pinned in `security_config.py` or be the one in `CUSTOM_TRUSTED_MODEL_SHA256`. If the named file is missing, nothing else is used instead. On Windows the file is locked between the check and the loading; other systems have no such lock. A model that uses the numbers of car, motorcycle, bus and truck for something else, or knows none of them, is refused.
- **A new trusted checksum** must come from whoever made the model, by another way than the file itself: for our own models from the training run, for standard models from a fresh official download. Never copy the checksum of an unknown file just because it is there. `ALLOW_CUSTOM_UNPINNED_MODELS=true` switches the check off for unknown models and is only for development.
- **`vit_sim/start.bat`** listens on 127.0.0.1 only.
- **Failures**: if the backend stops while starting, the launcher says so and makes no sign-in code. A slow start no longer switches the desktop app off. A block by Windows does, for a week or until `electron.exe` changes (delete `%LOCALAPPDATA%\Urban Flow\.electron_blocked_by_windows` to try again at once). If important files are missing, the launcher names them and starts nothing (FL-4).
- **Training scripts** (not in the release) load a stock model only if its checksum is right, also after a download. The two test scripts in `UrbanFlow-SimTraining` accept only the model they were made for, or one whose checksum you give with `--sha256` (FL-5). With a graphics card, Ultralytics itself also loads a small model of its own for a test at the start of a training; the scripts cannot check that one.

What stays: the launchers trust their own folder, so other users must not be able to write there (section 22). A launcher believes a program that already answers on port 8000. A shortcut that starts `electron.exe` directly does not clear `ELECTRON_RUN_AS_NODE`; that needs an Electron build with this switch turned off (fuses).

## 24. GitHub Actions (UF-18)

- **Tests really run**: the copyright check is a job of its own. As a step before the tests it kept all backend tests from running. CI also runs the simulator tests and every `frontend/test/*.test.mjs`.
- **Rights**: every run can only read the code, and the Git token is not left on the disk. Pull requests get no secrets.
- **Pinned**: actions by commit, Python packages by version and SHA-256 (`.github/locks`), npm packages by `package-lock.json`. After a change of the requirements run `python .github/locks/update_locks.py`. CI uses Python 3.13, like the app.
- **Production release** (a `v*` tag, or a manual run with "production"): only from a commit of `main`, only after all CI jobs passed, without shared caches, in the environment `release`.

Settings that only the owner of the repository can make on GitHub:

1. *Settings > Environments > release*: add required reviewers, allow only `main` and `v*` tags, and move the two PFX secrets there. Until then the environment asks nobody.
2. *Settings > Rules*: protect `main` (pull request and passed checks) and `v*` tags. The checks in the workflow file do not stop someone who may change that file and push a tag.
3. *Settings > Actions > General*: read-only token as default, approval for runs of first-time contributors.

What stays: npm packages run on the same computer that signs afterwards. A separate signing job or a cloud signing service would close that. Pinned actions and packages get no updates by themselves.

## 25. Vehicle counts (UF-19)

- **Whole-junction video**: a vehicle counts once, for the approach it came from. Before, a car that drove through counted again for the side where it left, and that side got green time for it.
- **Motorcycle in front of a car**: it is a vehicle of its own in road videos again, unless both boxes nearly coincide. This rule and its test had been lost in `cfdfbcb`.
- **Stored results**: an entry of the result cache is used only if it is a complete result for this road with a possible number. Otherwise the video is analysed again.

What stays: the count is as good as the detection. A vehicle that is hidden for long can count again. In photos and whole-junction videos, the standard model still treats a motorcycle that lies mostly inside the box of a car as the same vehicle. In photos wider than 1.35 : 1, the standard model never counts three fixed areas: the upper left edge, the middle of the bottom edge and the right edge. They were chosen for one overhead camera and can hide real vehicles in other pictures.

## 26. Uploaded photos and videos (UF-20)

- **Place, time and device**: `services/media_metadata.py` removes them from the app's copy before it is stored, in the server and in the desktop app. This includes Exif, GPS, XMP, comments, small second pictures, and the place in MP4 and AVI files. The file of the user is never changed.
- **What stays in the file**: the pixels and frames, the colour profile, and how a photo has to be turned. Without the last one, the vehicles would be counted for the wrong roads.
- **Browser caches**: private pictures are sent with `private, no-store`, now also by the desktop app. Before, browsers could keep them for one year.
- **Damaged files** are refused and deleted, because what cannot be read cannot be cleaned.

What stays: the recording time in the MP4 header, GPS data that some dashcams and action cameras store as a track of its own, and everything that can be seen in the picture (faces, number plates, burned-in text). The file name becomes the junction name if the user enters none. Uploads from before this change keep their data until they are deleted by age (section 5).

## Hardening update (3 Dec 2026)

- **Non-ASCII token safety**: token and ticket checks now compare UTF-8 bytes (`safe_equals`), so a malformed token returns 401 instead of raising an error.
- **No-store caching**: every `/api/` response carries `Cache-Control: no-store`, so reports are never cached by a browser or proxy.
- **Strict CORS headers**: only `Content-Type`, `Authorization`, `X-API-Token` and `X-Request-ID` are allowed, instead of a wildcard.
- **Quiet errors**: unexpected internal errors return a generic message to the client; details stay in the server log.
- **Leaner production install**: test-only packages moved to `requirements-dev.txt`.

## 27. Smaller points of the first audits (UF-21 to UF-25, VL-2, VL-6)

- **Saved plans**: a damaged report file gives `409` with a clear text, not an internal error. Two changes of the same report wait for each other inside one program. The web server and the desktop app are two programs: if both change the same report at the same moment, the later one wins.
- **Times**: the planner refuses text, true/false, NaN and infinity as a cycle time.
- **Clip names**: `northeast.mp4` is not taken for North and `cam10` not for camera 1. A clip that does not fit anywhere is named on the page instead of replacing another one.
- **Models**: files over 1 GB are not opened, and a model that failed its check is reported as not available. `ALLOW_CUSTOM_UNPINNED_MODELS` counts only while it is set.
- **Requests**: a request without a `Host` header is refused. Refused requests get the same security headers as all others. `ALLOWED_ORIGINS` accepts only addresses with `http`, `https` or `app`, never `null`. The server listens on `127.0.0.1` only, so `[::1]` is not an allowed host.
- **`backend/.env`** is read before all other settings, so the data folder and the model can be set there too.
- **Desktop app**: if its Python part ends, waiting requests end at once and the next one starts it again, at most three times in ten minutes. `electron.log` is kept to two files of 5 MB. Only `https` links to known sites open without a question.
- **Development server**: it takes the token only from `URBAN_FLOW_DEV_TOKEN` and passes requests only to this computer.
- **Showing videos in the desktop app**: at most 1 MB of a file is read at a time (`readApprovedMedia` in `safe-files.cjs`); the player asks for the parts it needs.
- **Settings for the Python part**: it gets only what Windows and Python need and the settings of Urban Flow (`worker-env.cjs`), not the keys of other programs. A new setting without the prefix `URBANFLOW_`, `URBAN_FLOW_` or `YOLO_` must be named there.
- **Speed on battery**: the engine asks Windows not to run it in power-saving mode (`services/cpu_speed.py`). It uses more battery only while it works.

What stays: an uploaded video is still held in memory while the desktop app receives it from its page (150 MB for each road). The Python part gets one key for all actions; both programs run as the same user, so the scopes between them are a guard against mistakes, not against an attacker on this computer.
