@echo off
rem Urban Flow - Adaptive Traffic Signal System
rem Copyright (c) 2026 Urban Flow. All rights reserved.
rem Opens the vehicle models in the Blender installed on this PC.
setlocal
set "B="
for /f "delims=" %%D in ('dir /b /ad /on "%ProgramFiles%\Blender Foundation\Blender *" 2^>nul') do if exist "%ProgramFiles%\Blender Foundation\%%D\blender.exe" set "B=%ProgramFiles%\Blender Foundation\%%D\blender.exe"
if not defined B (echo Blender was not found. Install it free from https://www.blender.org/download/ and try again.& pause & exit /b 1)
start "" "%B%" "%~dp0vehicles.blend"
