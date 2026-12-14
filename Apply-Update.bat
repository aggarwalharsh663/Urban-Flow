REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
setlocal
echo ============================================================
echo  Urban Flow - Installing Latest Video Feature Update
echo ============================================================
set "TARGET_DIR=%LOCALAPPDATA%\Programs\Urban Flow"
if not exist "%TARGET_DIR%" (
    echo [ERROR] Urban Flow installation not found at:
    echo "%TARGET_DIR%"
    echo Please install Urban Flow first, or run this update inside the installed folder.
    pause
    exit /b 1
)

echo Updating Urban Flow.exe...
copy /y "%~dp0Urban Flow.exe" "%TARGET_DIR%\Urban Flow.exe" >nul

echo Updating Frontend UI (4-Direction Video ^& Batch Picker)...
xcopy "%~dp0frontend\dist" "%TARGET_DIR%\frontend\dist" /E /I /Y >nul

echo Updating Video Tracker Backend Engine...
copy /y "%~dp0backend\services\video_tracker.py" "%TARGET_DIR%\backend\services\video_tracker.py" >nul
copy /y "%~dp0backend\ipc_worker.py" "%TARGET_DIR%\backend\ipc_worker.py" >nul

echo.
echo [SUCCESS] Urban Flow updated successfully!
echo You can now launch Urban Flow from your desktop shortcut or Urban Flow.exe.
echo.
pause