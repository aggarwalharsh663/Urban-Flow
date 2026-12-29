REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
setlocal
cd /d "%~dp0"

if not exist "package.json" (
    echo Could not find frontend\package.json.
    pause
    exit /b 1
)

where node.exe >nul 2>nul
if errorlevel 1 (
    echo Node.js was not found. Install Node.js 20 or newer, then try again.
    pause
    exit /b 1
)

where npm.cmd >nul 2>nul
if errorlevel 1 (
    echo npm was not found. Install Node.js with npm, then try again.
    pause
    exit /b 1
)

if not exist "node_modules\.bin\vite.cmd" (
    echo Frontend dependencies are not installed.
    echo Open a terminal in the frontend folder and run: npm install
    pause
    exit /b 1
)

REM The browser signs in with a one-time code, exactly as in the normal app (UF-01).
REM Opt-in only: with URBAN_FLOW_DEV_PROXY_AUTH=1 the Vite proxy adds URBAN_FLOW_DEV_TOKEN to every request (W-01).
REM Anything on this computer that can reach port 5174 then has full API access, so it is off by default.
set "URBAN_FLOW_DEV_TOKEN="
set "VITE_API_TOKEN="
set "VITE_API_URL="
set "PY_EXE="
REM Relative paths: the name of the folder must not become a part of the Python code below (UF-17)
if exist "..\backend\python\python.exe" (
    set "PY_EXE=..\backend\python\python.exe"
) else if exist "..\backend\.venv\Scripts\python.exe" (
    set "PY_EXE=..\backend\.venv\Scripts\python.exe"
)

if defined PY_EXE if "%URBAN_FLOW_DEV_PROXY_AUTH%"=="1" (
    for /f "tokens=*" %%T in ('%PY_EXE% -c "import sys; sys.path.insert(0, r'..\backend'); import security_config; print(security_config.get_or_create_api_token())"') do (
        set "URBAN_FLOW_DEV_TOKEN=%%T"
    )
)
if defined PY_EXE (
    start "" /b "%PY_EXE%" "..\backend\session_auth.py" open --base http://127.0.0.1:5174 --wait 90
) else (
    echo dev token not provisioned - run start.bat or create the backend venv
)

echo Starting the Urban Flow frontend at http://127.0.0.1:5174
echo Connecting to backend API via Vite dev server proxy
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort
if errorlevel 1 (
    echo.
    echo Frontend startup failed. Check the message above.
    pause
    exit /b 1
)

endlocal
