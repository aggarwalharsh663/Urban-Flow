@echo off
rem Urban Flow - Adaptive Traffic Signal System
rem Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
rem
rem Original Author & Sole Intellectual Property Owner: Urban Flow
rem Any additions, modifications, or contributed files to this project automatically
rem and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

rem Rebuilds every 3D asset of the VIT simulation. Takes about 6 minutes.
rem Manual edits saved in the .blend files are overwritten: change the .py files instead.
setlocal
set "B="
for /f "delims=" %%D in ('dir /b /ad /on "%ProgramFiles%\Blender Foundation\Blender *" 2^>nul') do if exist "%ProgramFiles%\Blender Foundation\%%D\blender.exe" set "B=%ProgramFiles%\Blender Foundation\%%D\blender.exe"
if not defined B (echo Blender was not found. Install it free from https://www.blender.org/download/ and try again.& pause & exit /b 1)
if "%~1"=="--no-pause" goto build
echo This makes all models and pictures again. The .blend files in this folder are replaced,
echo and changes you made in them by hand are lost. Copy such files somewhere else first.
choice /c YN /n /m "Continue? [Y/N] "
if not "%errorlevel%"=="1" exit /b 1
:build
set "OUT=%~dp0..\vit_sim\assets"
for %%K in (grid pier amen shop paver noise) do (echo Rendering %%K... & "%B%" -b --factory-startup -P "%~dp0build_surfaces.py" -- "%OUT%" %%K | findstr /b "WROTE")
echo Rendering rain, splashes and lens drops...
"%B%" -b --factory-startup -P "%~dp0build_rain.py" -- "%OUT%" | findstr /b "WROTE"
echo Building vehicles...
"%B%" -b --factory-startup -P "%~dp0build_vehicles.py" -- "%OUT%\vehicles.bin" | findstr /b "BUILT BYTES"
echo Done. Refresh the simulation page to see the changes.
if not "%~1"=="--no-pause" pause
