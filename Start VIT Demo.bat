@echo off
setlocal
cd /d "%~dp0"
title Urban Flow - VIT campus demo

set "PY_EXE="
if exist "backend\python\python.exe" set "PY_EXE=%~dp0backend\python\python.exe"
if not defined PY_EXE if exist "backend\.venv\Scripts\python.exe" set "PY_EXE=%~dp0backend\.venv\Scripts\python.exe"
if not defined PY_EXE if exist "%LOCALAPPDATA%\Programs\Urban Flow\backend\python\python.exe" set "PY_EXE=%LOCALAPPDATA%\Programs\Urban Flow\backend\python\python.exe"

if not defined PY_EXE (
    echo First run on this computer: setting up Python packages. This needs internet.
    powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "backend\setup.ps1"
    if exist "backend\.venv\Scripts\python.exe" set "PY_EXE=%~dp0backend\.venv\Scripts\python.exe"
)
if not defined PY_EXE (
    echo Python setup did not finish. Install Python 3.10 or newer and try again.
    pause
    exit /b 1
)

"%PY_EXE%" run_vit_demo.py %*
if errorlevel 1 pause
