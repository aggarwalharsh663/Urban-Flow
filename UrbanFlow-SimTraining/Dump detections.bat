REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
title Urban Flow - save model detections
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Urban Flow\backend\python\python.exe"
echo This runs the new model on every test video and saves what it sees. It can take 45-75 minutes.
echo Keep this window open and the laptop awake.
echo.
"%PY%" dump_detections.py result\urbanflow_sim_trained.pt data data_fresh %*
echo.
echo When it says DONE, send detections.zip (in this folder) to Claude.
pause
