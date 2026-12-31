@echo off
rem Urban Flow - Adaptive Traffic Signal System
rem Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
rem
rem Original Author & Sole Intellectual Property Owner: Urban Flow
rem Any additions, modifications, or contributed files to this project automatically
rem and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

cd /d "%~dp0" || exit /b 1
sumo -c campus.sumocfg --end 600 --fcd-output fcd.xml || exit /b 1
echo fcd.xml written - load it in the 3D viewer with 'Load SUMO run'
