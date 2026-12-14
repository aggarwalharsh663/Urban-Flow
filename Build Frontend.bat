REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
cd /d "%~dp0frontend"
echo Building Urban Flow frontend...
call npm run build > "%~dp0build-frontend.log" 2>&1
echo Exit code: %ERRORLEVEL% >> "%~dp0build-frontend.log"
type "%~dp0build-frontend.log"
echo.
echo Done. You can close this window.
pause
