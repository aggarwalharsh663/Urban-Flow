REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
title Urban Flow - counting test
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Urban Flow\backend\python\python.exe"
"%PY%" eval_counting.py %1
echo.
echo See counting_report.txt
pause
