REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
cd /d "%~dp0"
title TRAFFIC COMMAND: Urban Flow

where py >nul 2>&1
if %errorlevel%==0 (
    py -3 main\game.py
    goto :done
)

if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" main\game.py
    goto :done
)

python main\game.py

:done
if %errorlevel% neq 0 (
    echo.
    echo Failed to launch TRAFFIC COMMAND: Urban Flow. Make sure Python 3 is installed.
    pause
)
