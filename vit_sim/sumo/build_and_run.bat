@echo off
rem Urban Flow - Adaptive Traffic Signal System
rem Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
rem
rem Original Author & Sole Intellectual Property Owner: Urban Flow
rem Any additions, modifications, or contributed files to this project automatically
rem and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

cd /d "%~dp0" || exit /b 1
netconvert --node-files campus.nod.xml --edge-files campus.edg.xml --lefthand true --tls.layout incoming --tls.green.time 14 --tls.yellow.time 3 --tls.allred.time 1 --offset.disable-normalization true --junctions.corner-detail 5 --output-file campus.net.xml || exit /b 1
sumo-gui -c campus.sumocfg --start || exit /b 1
