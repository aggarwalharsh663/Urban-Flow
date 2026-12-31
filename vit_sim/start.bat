REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
setlocal
pushd "%~dp0" || exit /b 1
for %%F in (index.html graphics.js weather.js vendor\three.min.js assets\vehicles.bin launch.py launch.cjs) do if not exist "%%F" (
 echo Missing %%F.
 echo Extract the entire ZIP before starting.
 goto failed
)
py -3 -c "import sys;sys.exit(sys.version_info < (3,7))" >nul 2>&1
if not errorlevel 1 (
 py -3 launch.py
 goto finished
)
python -c "import sys;sys.exit(sys.version_info < (3,7))" >nul 2>&1
if not errorlevel 1 (
 python launch.py
 goto finished
)
where node >nul 2>&1
if not errorlevel 1 (
 node launch.cjs
 goto finished
)
echo Install Python 3.7+ or Node.js to run the simulation.
:failed
pause
popd
exit /b 1
:finished
if errorlevel 1 goto failed
popd
