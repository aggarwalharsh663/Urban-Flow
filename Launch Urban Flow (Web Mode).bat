REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Harsh Aggarwal <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Harsh Aggarwal
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Harsh Aggarwal.

﻿@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo  Urban Flow - Adaptive Traffic Signal System
echo  Launching Smart App Control Compliant Mode...
echo ============================================================

set "PYTHON_EXE=%~dp0backend\python\python.exe"

if not exist "%PYTHON_EXE%" (
    echo [ERROR] Backend Python runtime not found at:
    echo "%PYTHON_EXE%"
    pause
    exit /b 1
)

start "Urban Flow Engine" /min "%PYTHON_EXE%" -m uvicorn main:app --host 127.0.0.1 --port 8000 --app-dir "%~dp0backend"

timeout /t 2 /nobreak >nul
start http://127.0.0.1:8000/
exit /b 0
