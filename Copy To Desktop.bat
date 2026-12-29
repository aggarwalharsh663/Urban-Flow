REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
title Copy Urban Flow to Desktop
set "SRC=%~dp0"
set "DST=%USERPROFILE%\Desktop\Urban Flow"
echo Copying Urban Flow to "%DST%" ...
REM Only files approved for release are copied. Tokens, .env files, uploads and reports stay here (UF-04).
set "PY=%SRC%backend\python\python.exe"
if not exist "%PY%" set "PY=%SRC%backend\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%SRC%release_packaging.py" stage "%DST%" > "%SRC%copy-to-desktop.log" 2>&1
set RC=%ERRORLEVEL%
echo Exit code: %RC% >> "%SRC%copy-to-desktop.log"
if %RC% EQU 0 (echo Done. The copy is on your Desktop in the folder "Urban Flow".) else (echo Nothing was copied, or the copy is not complete. See copy-to-desktop.log)
pause
