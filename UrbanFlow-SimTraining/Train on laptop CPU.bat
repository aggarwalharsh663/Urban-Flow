REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
title Urban Flow - simulation model training (laptop CPU)
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Urban Flow\backend\python\python.exe"
if not exist "%PY%" (echo Urban Flow Python not found & pause & exit /b 1)
echo This runs on the CPU and is slow. Do NOT click inside this window while it runs
echo (clicking pauses it). For the best quality use Google Colab - see README.txt.
"%PY%" train_sim.py
echo.
echo Finished. To test this model, open a command window here and type:
echo    "Test counting.bat" --sha256 [the SHA256 from result\report.txt]
pause
