# Urban Flow v1.0 — Integrated Multi-Junction Desktop Release Notes

## Overview
Urban Flow v1.0 bundles the FastAPI + React + YOLOv8 adaptive traffic signal system together with the integrated 3D `TrafficSimulation` engine (`simulator/`), interactive 2D Leaflet corridor map, normalized camera/simulation input layer, predictive platoon coordinator, emergency vehicle priority coordinator, and automated 4-mode evaluation framework.

## Included Components
- **Main Application (`backend/`, `frontend/dist/client/`)**: FastAPI backend on `127.0.0.1:8000`, pre-built React/TanStack production UI, and YOLOv8 weights (`backend/yolov8n.pt`, `backend/yolov8_sim.pt`).
- **Integrated 3D Simulator (`simulator/`)**: Custom 3D Three.js + Python traffic simulator on `127.0.0.1:8765` supporting 3–4 connected junctions, Indian left-side driving, fixed/adaptive/coordinated modes, and emergency preemption.
- **Smart App Control-Compatible Launcher (`launch_app.py`, `Urban Flow.exe`)**:
  - Verifies critical assets (`verify_critical_assets()`), starts both `simulator` and `backend` strictly on `127.0.0.1`, performs startup HTTP health checks, and gracefully terminates child processes on exit (`stop_services()`).
  - Falls back automatically to Microsoft-signed Edge App mode (`msedge --app=http://127.0.0.1:8000/`) when unsigned Electron binaries are blocked by Windows 11 Smart App Control.
- **Offline Operation**: Local HTML5 `<canvas>` Leaflet grid tiles, bundled `three.min.js`, and local YOLOv8 weights operate with zero external internet dependency.

## Installation Instructions
### Option 1: Windows Installer (`Urban Flow Setup.exe`)
1. Run `Urban Flow Setup.exe`.
2. Follow the setup wizard to install to `%LOCALAPPDATA%\Programs\Urban Flow` (per-user install, no admin elevation required).
3. Launch via the Desktop / Start Menu **Urban Flow** shortcut.
4. **Uninstall**: Use Windows *Settings → Apps → Installed apps → Urban Flow → Uninstall* (or run the generated `uninstall.bat` / uninstaller in `%LOCALAPPDATA%\Programs\Urban Flow`).

### Option 2: Standalone Portable ZIP (`Urban-Flow-v1.0-Standalone.zip`)
1. Extract `Urban-Flow-v1.0-Standalone.zip` to a local folder (e.g. `C:\Urban-Flow`).
2. Double-click `Run Urban Flow.bat` (or run `py launch_app.py`).

## Known Limitations & Disclosures
1. **Code Signing**: The bundled binaries (`Urban Flow.exe`, `updater.exe`, `Urban Flow Setup.exe`) are **not** publicly code-signed by a commercial EV/OV CA unless a trusted code-signing certificate is present in `Cert:\CurrentUser\My` at build time. Windows 11 Smart App Control compatibility is achieved via the Microsoft Edge App-mode launcher fallback.
2. **Indian Ambulance Vision Model**: The dedicated `AmbulanceDetector` vision model (`models/indian_ambulance_yolov8n.pt`) is scaffolded and marked `model_trained: false` until trained and validated on a licensed Indian ambulance dataset; simulated emergency events and general YOLOv8 vehicle detection work out of the box.
3. **Localhost-Only**: Both `127.0.0.1:8000` and `127.0.0.1:8765` bind exclusively to loopback and are not exposed to external networks.
