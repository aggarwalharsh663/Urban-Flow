#!/bin/sh
# needs SUMO 1.15+ on PATH (https://eclipse.dev/sumo)
cd "$(dirname "$0")"
netconvert --node-files campus.nod.xml --edge-files campus.edg.xml --lefthand true --tls.layout incoming --tls.green.time 14 --tls.yellow.time 3 --tls.allred.time 1 --offset.disable-normalization true --junctions.corner-detail 5 --output-file campus.net.xml
sumo-gui -c campus.sumocfg --start
