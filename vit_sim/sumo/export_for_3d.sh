#!/bin/sh
cd "$(dirname "$0")"
sumo -c campus.sumocfg --end 600 --fcd-output fcd.xml
echo "fcd.xml written - load it in the 3D viewer with 'Load SUMO run'"
