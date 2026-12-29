@echo off
REM Starts the Urban Flow backend with the model trained on the TrafficSimulation traffic-light cameras.
REM This does not change camera_geometry.json or any default setting; close this window and use
REM run-backend.bat as usual for real camera videos.
REM The checksum of this model is pinned in security_config.py (UF-17).
setlocal
cd /d "%~dp0"
set "YOLO_MODEL_PATH=%CD%\simulation_model\urbanflow_junction.pt"
set "URBANFLOW_CAMERA_GEOMETRY=%CD%\simulation_model\camera_geometry_simulation.json"

set URBANFLOW_ZONE_BORDER_MARGIN=0
echo Using simulation model: %YOLO_MODEL_PATH%
call ".\run-backend.bat"
