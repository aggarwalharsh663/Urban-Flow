# Urban Flow v1.0 — Integrated Multi-Junction Desktop Release Notes

## Overview
Urban Flow v1.0 bundles the FastAPI + React + YOLOv8 adaptive traffic signal system together with the integrated 3D `TrafficSimulation` engine (`simulator/`), 2D Leaflet corridor map (in the source, not yet on a screen of the app), normalized camera/simulation input layer, predictive platoon coordinator, emergency vehicle priority coordinator, and automated 4-mode evaluation framework.

## Included Components
- **Main Application (`backend/`, `frontend/dist/client/`)**: FastAPI backend on `127.0.0.1:8000`, pre-built React/TanStack production UI, and YOLOv8 weights (`backend/yolov8n.pt` for photos and videos; `backend/urbanflow_vit_weather.pt` for the VIT demo only).
- **Integrated 3D Simulator (`simulator/`)**: Custom 3D Three.js + Python traffic simulator on `127.0.0.1:8765`. It is a simulation and controls no real signals. It supports 3–4 connected junctions, Indian left-side driving, fixed/adaptive/coordinated modes, and emergency preemption.
- **Launcher (`launch_app.py`, `Urban Flow.exe`)**:
  - Starts the Electron desktop app, which needs no server. In Edge App mode, `launch_app.py` starts `backend` on `127.0.0.1` and waits until it answers. It starts `simulator` too only with `URBANFLOW_START_SIMULATOR=1`; otherwise use `python simulator/main/game.py`.
  - Falls back automatically to Microsoft-signed Edge App mode (`msedge --app=http://127.0.0.1:8000/`) when Windows does not allow the Electron program to start. The Windows protection stays on.
- **Offline Operation**: Photo and video analysis, signal plans and the corridor simulator work without internet. The VIT live simulation works without internet too, with its map library, fonts and MP4 recorder. Only satellite pictures and street maps come from outside servers.

## Installation Instructions
### Option 1: Windows Installer (`Urban Flow Setup.exe`)
1. Run `Urban Flow Setup.exe`.
2. Follow the setup wizard to install to `%LOCALAPPDATA%\Programs\Urban Flow` (per-user install, no admin elevation required).
3. Launch via the Desktop / Start Menu **Urban Flow** shortcut.
4. **Uninstall**: There is no uninstaller. Close Urban Flow and delete the folder `%LOCALAPPDATA%\Programs\Urban Flow` and the shortcuts. Your uploads and reports are normally in that folder too (`backend\uploads`, `backend\reports`).

### Option 2: Standalone Portable ZIP (`Urban-Flow-v1.0-Standalone.zip`)
1. Extract `Urban-Flow-v1.0-Standalone.zip` to a local folder (e.g. `C:\Urban-Flow`).
2. Double-click `Run Urban Flow.bat` (or run `py launch_app.py`).

## Known Limitations & Disclosures
1. **Code Signing**: A production release is signed: `Urban Flow Setup.exe`, `Urban Flow.exe` and `updater.exe` carry the publisher's certificate and a timestamp. A development build is not signed, and its build log and `*.signing.json` file say so. No signed release exists until a certificate from a public certificate authority is available. A signature does not promise that Windows never shows a warning. See `SECURITY.md`, section 13.
2. **Indian Ambulance Vision Model**: The dedicated `AmbulanceDetector` vision model (`models/indian_ambulance_yolov8n.pt`) is scaffolded and marked `model_trained: false` until trained and validated on a licensed Indian ambulance dataset; emergency events are simulated only. General YOLOv8 vehicle detection works out of the box.
3. **Localhost-Only**: Both `127.0.0.1:8000` and `127.0.0.1:8765` bind exclusively to loopback and are not exposed to external networks.
