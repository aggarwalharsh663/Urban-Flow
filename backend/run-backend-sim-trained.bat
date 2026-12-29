REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
REM Urban Flow backend for SIMULATION videos: simulation-trained model + tuned counting settings.
REM Real camera videos: use the normal run-backend.bat instead.
REM setlocal: this model and its checksum must not stay set in the window for later programs (UF-17).
setlocal
cd /d "%~dp0"
set "YOLO_MODEL_PATH=%CD%\urbanflow_sim_trained.pt"
set "CUSTOM_TRUSTED_MODEL_SHA256=ed7fd7f80125dc1a6a7d170d38fa0a7aefc34a3a77d62ff835a17ab5b47d51da"
set "URBANFLOW_CAMERA_GEOMETRY=%CD%\geometry_sim.json"
set URBANFLOW_ZONE_BORDER_MARGIN=0
set URBANFLOW_EDGE_ASPECT=9
set URBANFLOW_MIN_SAMPLE_FPS=4
set URBANFLOW_MIN_BOX_PX=0
set URBANFLOW_MIN_BOX_FLOOR=4
call ".\run-backend.bat"
