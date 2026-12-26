# VIT Vellore Campus — SUMO traffic model

Roads, building footprints, the campus boundary, lake, railway, parking lots and sports grounds come from
OpenStreetMap (© OpenStreetMap contributors, ODbL), in real metres (1 unit = 1 m, centred on the campus).
The Tiruvalam - Katpadi Road is 2 lanes each way; campus roads are 1 lane each way. Service passages that run
under or right against buildings in OpenStreetMap are left out, so no road touches a building (checked automatically).
Major junctions with room for a signal have an imaginary traffic light (28 in total); the rest are give-way junctions.

## Files
| File | What it is |
|---|---|
| `campus.nod.xml` | 358 nodes: 28 signalised junctions, give-way junctions, bends and road ends. Named gates and junctions are in the comments |
| `campus.edg.xml` | 788 one-way edges (394 two-way road pieces). Main road 2 lanes each way at 50 km/h, campus roads 1 lane at 30 km/h |
| `campus.poly.xml` | Lake, railway, campus boundary, 20 parking/sports/pool areas, 269 building outlines with heights, and a marker at every signal |
| `campus.rou.xml` | Indian campus vehicle mix and flows between the main road, the gates and road ends inside campus |
| `campus.sumocfg` | Simulation config: left-hand traffic, 0.5 s steps, 1 hour |
| `campus.view.xml` | sumo-gui view settings ("real world" scheme) |

## Run it
1. Install SUMO 1.15 or newer from https://eclipse.dev/sumo and make sure `netconvert` and `sumo-gui` are on your PATH.
2. Double-click `build_and_run.bat` on Windows, or run `sh build_and_run.sh` on Linux or macOS.

The script builds `campus.net.xml` with:
```
netconvert --node-files campus.nod.xml --edge-files campus.edg.xml --lefthand true \
  --tls.layout incoming --tls.green.time 14 --tls.yellow.time 3 --tls.allred.time 1 \
  --offset.disable-normalization true --junctions.corner-detail 5 --output-file campus.net.xml
```
`--tls.layout incoming` gives each approach its own green, one after another, so no turning movements conflict.
`--offset.disable-normalization` keeps the coordinates identical to the 3D viewer.

## 3D
* **In SUMO:** in sumo-gui, open a new 3D view from the View menu, if your build includes the OpenSceneGraph 3D view (the official Windows builds do).
* **In the web viewer:** run `export_for_3d.bat` (or `.sh`). It runs 10 minutes headless and writes `fcd.xml`. In the 3D viewer, click **Load SUMO run** and pick that file. The viewer then replays SUMO's own vehicle positions in 3D.
  During a replay, the viewer's signal lights keep their own timing. Their phase order may differ from SUMO's.

## Tweaks
* Signal timings: change the `--tls.*` options, or use `--tls.default-type actuated` for SUMO's own actuated control.
* More or less traffic: scale every `vehsPerHour` in `campus.rou.xml`, or run `sumo-gui -c campus.sumocfg --scale 1.5`.
* Random demand instead: `python %SUMO_HOME%/tools/randomTrips.py -n campus.net.xml -r random.rou.xml -e 3600 -p 2`.

The files were checked for well-formed XML and full connectivity, but not built with netconvert here (SUMO is not installed in my workspace). If netconvert warns, the warnings name the junction.
