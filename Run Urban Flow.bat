REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo  Urban Flow - Adaptive Traffic Signal System
echo  Launching Local AI Models and Desktop Application...
echo ============================================================

set "PY_EXE="
if exist "%~dp0backend\python\python.exe" (
    set "PY_EXE=%~dp0backend\python\python.exe"
) else if exist "%~dp0backend\.venv\Scripts\python.exe" (
    set "PY_EXE=%~dp0backend\.venv\Scripts\python.exe"
)

if not defined PY_EXE (
    where python.exe >nul 2>nul
    if not errorlevel 1 (
        set "PY_EXE=python.exe"
    )
)

if not defined PY_EXE (
    echo [ERROR] Python was not found. Please ensure backend\python\python.exe exists.
    pause
    exit /b 1
)

if not exist "%~dp0launch_app.py" (
    echo [ERROR] Application launcher script was not found.
    pause
    exit /b 1
)
"%PY_EXE%" "%~dp0launch_app.py"
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
