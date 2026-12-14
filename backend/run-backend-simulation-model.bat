REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
REM Starts the Urban Flow backend with the model trained on the TrafficSimulation traffic-light cameras.
REM This does not change camera_geometry.json or any default setting; close this window and use
REM run-backend.bat as usual for real camera videos.
cd /d "%~dp0"
set "YOLO_MODEL_PATH=%~dp0simulation_model\urbanflow_junction.pt"
set "CUSTOM_TRUSTED_MODEL_SHA256=ff8c6d1e4657804164d32be88c899688ac21bfb284cbb34341446b59808dd6f5"
set "URBANFLOW_CAMERA_GEOMETRY=%~dp0simulation_model\camera_geometry_simulation.json"

set URBANFLOW_ZONE_BORDER_MARGIN=0
echo Using simulation model: %YOLO_MODEL_PATH%
call "%~dp0run-backend.bat"
