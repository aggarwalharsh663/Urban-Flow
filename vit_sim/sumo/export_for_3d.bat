@echo off
rem Urban Flow - Adaptive Traffic Signal System
rem Copyright (c) 2026 Urban Flow. All rights reserved.
cd /d %~dp0
sumo -c campus.sumocfg --end 600 --fcd-output fcd.xml
echo fcd.xml written - load it in the 3D viewer with 'Load SUMO run'
