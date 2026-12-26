@echo off
title Urban Flow - counting test
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Urban Flow\backend\python\python.exe"
"%PY%" eval_counting.py %1
echo.
echo See counting_report.txt
pause
