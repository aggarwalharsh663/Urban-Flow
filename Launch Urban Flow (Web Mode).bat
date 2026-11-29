REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Harsh Aggarwal <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Harsh Aggarwal
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Harsh Aggarwal.

﻿@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=%~dp0backend\python\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [ERROR] Python not found.
    pause
    exit /b 1
)

start "" "%PYTHON_EXE%" "%~dp0run_web.py"
exit /b 0
