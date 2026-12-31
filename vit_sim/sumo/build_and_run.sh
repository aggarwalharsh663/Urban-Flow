#!/bin/sh
# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

set -e
# needs SUMO 1.15+ on PATH (https://eclipse.dev/sumo)
cd "$(dirname "$0")"
netconvert --node-files campus.nod.xml --edge-files campus.edg.xml --lefthand true --tls.layout incoming --tls.green.time 14 --tls.yellow.time 3 --tls.allred.time 1 --offset.disable-normalization true --junctions.corner-detail 5 --output-file campus.net.xml
sumo-gui -c campus.sumocfg --start
