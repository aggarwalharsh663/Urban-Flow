REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
setlocal
cd /d "%~dp0"

REM These settings would turn Electron into a plain Node.js program or load other code into it (UF-17)
set "ELECTRON_RUN_AS_NODE="
set "NODE_OPTIONS="

if exist "%~dp0frontend\node_modules\electron\dist\electron.exe" (
    start "" "%~dp0frontend\node_modules\electron\dist\electron.exe" "%~dp0frontend"
    exit /b 0
)

echo [Error] Bundled Electron runtime was not found at:
echo         "%~dp0frontend\node_modules\electron\dist\electron.exe"
echo Please verify that frontend dependencies are installed.
pause
exit /b 1
