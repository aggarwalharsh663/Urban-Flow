# Adaptive Traffic Signal System

A full-stack decision-support prototype that counts vehicles in junction images and videos with a locally stored YOLOv8 model. The deterministic Python planner recommends a fair 120-second green-time allocation. Nothing in this project connects to or controls real traffic signals. All analysis runs locally on this computer; no images or videos are sent to any cloud service.

## Security & Hardening

Urban Flow includes a centralized security architecture (`backend/security_config.py`). It answers the findings of several security audits. What each fix covers, and what stays open, is in [SECURITY.md](SECURITY.md). The work was checked by the project's own tests, not by an independent penetration test:
- **API Authentication**: Per-install master token in `.urban_flow_token`, encrypted on Windows (on macOS and Linux protected only by file permissions) and never sent to a browser. Browsers get a session that expires and can be revoked.
- **CORS Restricted**: Wildcard CORS eliminated; strict allowlist for local origins and `app://urbanflow`.
- **Path Traversal Defenses**: Strict directory containment and dotfile protection on the Electron `app://` protocol.
- **Upload Hardening**: Strict extension allowlists, magic bytes verification, size limits (100 MB, or 150 MB for each of four direction videos), and uploads served so that they cannot run as scripts.
- **Privacy Controls**: All YOLO processing is local; uploaded images and videos never leave this computer.
- **Resource Protections**: Sliding-window rate limiting, inference concurrency caps, and automated storage retention.
- **Input Validation**: Strict integer checks, booleans rejected, and vehicle counts capped at 10,000.
- **Supply Chain**: Pinned direct dependencies in `requirements.txt`, a full list for Python 3.13 on Windows in `requirements.lock`, using official PyPI.

For full architectural details, see [SECURITY.md](SECURITY.md).

## Team Details:-
Frontend:-Divy Dixit and Prisha Singhvi
Backend:- Harsh Aggarwal
Logo Designing:- Kavy Agarwal

## Prerequisites

- Windows 10/11 (commands below use PowerShell), macOS, or Linux.
- Python **3.10 or newer**. The app is built and tested with 3.13. The setup script uses the installed Python interpreter and creates an isolated virtual environment.
- Node.js 20 or newer and npm.
- A local YOLOv8 weights file for image/video analysis. `backend/urbanflow_india.pt` and `backend/yolov8n.pt` are included; the ZIP file of this edition also contains `yolov8s.pt` and `yolov8m.pt`. The detector uses the first file it finds: `urbanflow_india.pt`, `yolov8s.pt`, `yolov8n.pt`, `yolov8m.pt`, `urbanflow_vit_sim.pt`. Simulated-data mode does not need model weights.

- For Windows, install the Python package dependencies in a virtual environment. A CUDA-capable GPU is optional; CPU inference works but may be slower.

## Project layout

```text
backend/
  main.py
  services/
    detection.py

    planning.py
  uploads/       # uploaded originals and annotated frames, stored locally
  reports/       # generated JSON signal plans, stored locally
  requirements.txt
frontend/
  src/
  package.json
```

## Models and training material

These folders are for development and are not part of a release. Their pictures, videos and training results are not in Git, so a model cannot be rebuilt from a fresh copy alone. The scripts show how the training was done.

| Path | What it is for |
|---|---|
| `backend/urbanflow_india.pt` | Photos and videos. Trained for Indian roads |
| `backend/yolov8n.pt` | Standard model, used if the India model is missing |
| `backend/urbanflow_vit_weather.pt` | Photos and videos in the program started with `Start VIT Demo.bat` |
| `backend/urbanflow_vit_sim.pt` | Older VIT model, kept as a backup |
| `backend/simulation_model/urbanflow_junction.pt` | Model of `run-backend-simulation-model.bat` |
| `UrbanFlow-SimTraining/` | Training and counting test for the corridor simulation (`urbanflow_sim_trained.pt`) |
| `VIT_SimTraining_Exact/` | Training for the VIT simulation with exact boxes (writes `urbanflow_vit_sim.pt`) |
| `blender/` | Sources of the 3D files in `vit_sim/assets/`. `Rebuild 3D Assets.bat` makes them again |

The backend checks the SHA-256 of a model before it loads it (`KNOWN_MODEL_HASHES` in `backend/security_config.py`). Add the new checksum there after training.

## Setup

### 1. Install the Python backend

From the project root, open PowerShell and run the launcher:

```powershell
.\start-local.ps1
```

On Windows, double-click `start.bat` in the project folder to start both the backend and frontend. The frontend opens at **http://127.0.0.1:5174** and targets the API at **http://127.0.0.1:8000**. The browser is signed in with a one-time link; the page never gets the token.

To install only the backend:

```powershell
.\backend\setup.ps1
```

If PowerShell prevents running scripts, use `start.bat` instead. There is no need to change a Windows security setting.

### 2. YOLOv8 weights

`backend/urbanflow_india.pt` and `backend/yolov8n.pt` (the smallest standard model) are part of the project, so nothing has to be downloaded. The detector takes the first of these files in `backend`: `urbanflow_india.pt`, `yolov8s.pt`, `yolov8n.pt`, `yolov8m.pt`, `urbanflow_vit_sim.pt`. If `yolov8s.pt` is not there yet and you want this larger model, download the official file from [the YOLOv8 model page](https://docs.ultralytics.com/models/yolov8/) into `backend`. It is used if the India model is missing. `yolov8m.pt` is used only if the other three are missing or if `YOLO_MODEL_PATH` names it. Files with other contents than the known official ones are refused.

If `yolov8n.pt` is missing, download it in PowerShell from the `backend` directory:

```powershell
Invoke-WebRequest -Uri "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt" -OutFile ".\yolov8n.pt"
```

Save/keep the file as:

```text
backend/yolov8n.pt
```

Keep the original model filename. The detector weights are stored locally and loaded by Ultralytics for inference on this computer. Git ignores `yolov8s.pt` and `yolov8m.pt`. `setup.ps1` installs the Python packages from the official PyPI. If weights are absent, the API returns an explicit setup error. Simulated mode remains available.

### Which model runs

| How Urban Flow starts | Model that finds the vehicles |
|---|---|
| Normal start (desktop app, `Run Urban Flow.bat`, `run-backend.bat`) | The first file found in the order given above. That is `urbanflow_india.pt` |
| `Start VIT Demo.bat` | `urbanflow_vit_weather.pt` |
| `backend/run-backend-simulation-model.bat` | `simulation_model/urbanflow_junction.pt` |
| `backend/run-backend-sim-trained.bat` | `urbanflow_sim_trained.pt`, which is not in Git |
| `YOLO_MODEL_PATH` is set | Exactly that file. If it is missing, photo and video analysis stops with an error; no other model takes its place |

- `yolov8n`, `yolov8s` and `yolov8m` are the unchanged standard models of Ultralytics. `urbanflow_india.pt` was trained further on 5,000 pictures of real Bengaluru cameras, street photos and pictures of our simulation. The Bengaluru pictures come from the UVH-26 dataset of the Indian Institute of Science (IISc), licence CC BY 4.0, <https://huggingface.co/datasets/iisc-aim/UVH-26>. The other `urbanflow_...` models were trained further on pictures of our simulations, not on real streets. "VIT" is the university whose campus is simulated, not a type of AI model.
- `urbanflow_vit_sim.pt` is the last choice, so it normally never runs.
- The model is loaded once and stays until the program is restarted. `GET /api/health` (`model_name`) and the note under each photo or whole-junction video result name the model that is really loaded.
- The choice belongs to whoever starts the program. No request to the app can change it.

The dashboard reports backend, vision-package and model readiness. If dependencies are missing, run `.\backend\setup.ps1` and restart the backend.


### 3. Install frontend dependencies

In a second terminal:

```powershell
cd frontend
npm install
```

The UI uses Tailwind CSS through the local Vite build.

## Run locally

`start.bat` starts the backend and the frontend. To start them by hand, begin with the backend:

```powershell
cd backend
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

In a second terminal:

```powershell
cd frontend
npm run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Then sign the browser in from a third terminal (`start.bat` and `run-frontend.bat` do this for you):

```powershell
python backend/session_auth.py open --base http://127.0.0.1:5174
```

`link` instead of `open` prints the one-time address, for example for a remote development environment. The frontend expects its backend at **http://127.0.0.1:8000**. The website retries the API connection every five seconds. The page never holds a token; see [SECURITY.md](SECURITY.md).

Use the header control to switch between dark and light views. The preference is stored in this browser. The supplied UrbanFlow wordmark is kept locally in `frontend/public/`, with a light-background version and a recolored transparent version for dark mode.

## Demo workflow

1. **Image:** choose a JPG/JPEG/PNG junction image, inspect its preview, and select **Analyse traffic**. Local YOLO runs full-frame prediction to draw boxes for cars, motorcycles, buses, and trucks. Review the results and correct the four direction totals when a model misses or double-counts vehicles; applying the correction recalculates and saves the signal plan.
2. **Video:** choose an MP4 or AVI and run the same analysis. Frames are sampled across the whole clip (about 3 per second, up to 48), each frame is detected with the same rules as a photo, and vehicles are tracked between frames so each one is counted once, under the approach it first appeared on. The busiest sampled frame is annotated. For one clip per approach, use the four-direction upload instead. The original video is stored locally.
3. **Four approach videos (one camera per approach):** each camera should look along its approach towards the junction. Only vehicles whose wheels are **behind the zebra crossing on that approach** are counted; vehicles already past the crossing, on the cross street, beyond the junction or on the opposite carriageway are ignored. The counting zone comes from `backend\camera_geometry.json`. The shipped `camera_geometry.json` contains only uncalibrated defaults (no per-camera `approach_zone` polygons), so counting uses automatic zebra-crossing detection, or a fixed line at 35% of the height (`stop_line_y`) when no crossing is visible. The annotated preview shades the zone so you can check it.
4. **Simulated counts:** switch to **Simulated data**, choose Balanced traffic, Heavy North traffic, Rush hour, or Low night traffic, or enter counts for each direction, then run the simulation. Simulations work without model weights.
5. Review the signal plan, set or edit the junction name, inspect the counts, annotated frame, chart, explanation, and cycle summary, and download a Markdown report.

Uploads and annotated frames are written under `backend/uploads/`; each generated plan is saved as a JSON file under `backend/reports/`. Automatic storage retention (`cleanup_storage`) evicts expired or over-quota local files as described in [SECURITY.md](SECURITY.md); export any results you need to keep.

## Direction zones and signal logic

In photos and whole-junction videos, direction is estimated from the nearest image edge of each detected box centre (top=North, bottom=South, right=East, left=West). YOLOv8 runs a 1280-pixel full-frame prediction and merges overlapping boxes. Overhead views, small vehicles, occlusion, and unusual camera placement can still result in missed or duplicate detections, so users can review and correct direction totals before using the plan. Zone assignment for photos is isolated in `backend/services/detection.py`. For direction videos, you can draw a zone for each camera in the app, below the analysis card. It is saved in `backend\camera_geometry.json` (see `camera_geometry.example.json`).

`calculate_green_times` in `backend/services/planning.py` is deterministic and separate from the model. It allocates the configured full-cycle budget (default 120 seconds, including 3s yellow per phase = 12s clearance + 108s green) with an adaptive floor and cap for each approach; the remaining green time is distributed proportionally to vehicle counts. When counts are equal, green time is divided evenly (27s green, 3s yellow, 90s red, 93s red+yellow wait per direction on a 120-second cycle).

## API

- `POST /api/session/login`, `GET /api/session`, `POST /api/session/logout`, `POST /api/session/revoke-all` — browser sessions. All other endpoints below except health need a session or a token.
- `GET /api/health` — local API and YOLO model availability.
- `POST /api/analyse-image` — multipart field `file`, JPG/JPEG/PNG.
- `POST /api/analyse-video` — multipart field `file`, MP4/AVI.
- `POST /api/analyse-multi-video` — one to four direction videos.
- `POST /api/calculate-signal-plan` — JSON `{ "junction_name": "Example", "counts": { "North": 1, "South": 2, "East": 3, "West": 4 } }`.
- `POST /api/simulate` — same JSON shape, stored as a simulated report.
- `GET /api/reports/{report_id}` — fetch a locally stored signal plan.
- `PUT /api/reports/{report_id}/cycle` — change the cycle time of a saved plan.
- `PUT /api/reports/{report_id}/counts` — save visually reviewed direction counts and recalculate its plan.
- `GET /uploads/{filename}` — view locally stored original/annotated assets.
- `GET /api/camera-zones`, `PUT /api/camera-zones/{direction}` — counting zones of the direction cameras.

The endpoints under `/api/vit`, `/api/simulator`, `/api/v1/bridge`, `/api/v1/traffic-input` and `/api/v1/corridor` belong to the simulations and to experiments with them. They control no real signals. This edition comes without the corridor simulator, so `/api/simulator` and `/api/v1` answer `503` or "not connected".

## Safety, limitations, and future work

- This is a decision-support prototype. It does **not** directly control real traffic lights.
- YOLO detections and approach assignments can be inaccurate in poor weather, darkness, occlusion, crowded scenes, or unusual camera placement. Review counts before using a plan.
- Videos are analysed in samples, not frame by frame. A vehicle that is hidden for long can be counted twice, and a fast one can be missed. The nearest image edge is only a simple proxy for the approach direction.
- Videos are analysed at 640 px by default (before the corridor version: 960 px, with extra steps for low-resolution videos and a separate confidence limit for each class). Small and distant vehicles are missed more often than then, so do not use older counting results as a claim. `URBANFLOW_VIDEO_IMGSZ` changes the size.
- The India model was tested on about 260 daytime pictures of real Bengaluru cameras that were not used for training (26 December 2026, on Colab, picture size 1280): it found 87 % of the vehicles, with 87 % count accuracy. It was not tested on real roads at night or in rain, or on your own cameras. The figures in `VIT-DEMO.md` come from simulation pictures.
- The deterministic green-time calculation is an illustrative rule, not a validated traffic-engineering model. Yellow/all-red values and cycle assumptions are demonstration values only.
- Real deployment requires traffic-engineering and authority approval, pedestrian phases, emergency-vehicle priority, accessibility provisions, hardware fail-safes, secure operational design, extensive testing, and applicable regulatory review.
- Planned improvements include tests with real junction cameras. Do not use the recommendations as live signal-control instructions.
