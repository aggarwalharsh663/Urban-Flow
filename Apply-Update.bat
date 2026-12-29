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

REM Files are never copied from here into the installation. The updater that is already installed checks the
REM signature of the package with its own key, and only then installs it (UF-08).
set "PACKAGE=%~1"
if "%PACKAGE%"=="" set "PACKAGE=%~dp0UrbanFlow-Update.zip"
if not exist "%PACKAGE%" (
    echo [ERROR] No update package. Put UrbanFlow-Update.zip next to this file, or drop the package on this file.
    pause
    exit /b 1
)
if not exist "%TARGET_DIR%\updater.exe" (
    echo [ERROR] This installation has no updater. Please use Urban Flow Setup.exe to get the new version.
    pause
    exit /b 1
)
start "" /wait "%TARGET_DIR%\updater.exe" "%PACKAGE%"
if errorlevel 1 (
    echo.
    echo [ERROR] The update was not installed. The version you had is still there.
    pause
    exit /b 1
)
echo.
echo [SUCCESS] Urban Flow updated successfully!
echo You can now launch Urban Flow from your desktop shortcut or Urban Flow.exe.
echo.
pause
