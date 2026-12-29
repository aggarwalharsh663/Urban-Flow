# VIT Vellore Campus - 3D Traffic Sim

Double-click **start.bat** (needs Python or Node.js; or open `index.html` in Chrome or Edge). The simulation runs without internet; all libraries and fonts are in `vendor/`. Only the pictures of the 2D street map and the satellite view come from the internet.

## How the map was built
* Positions and shapes: every road, building footprint, the campus boundary wall, VIT Lake, the railway, parking lots,
  sports grounds and pools come from OpenStreetMap (© OpenStreetMap contributors, ODbL), which is traced from aerial imagery
  and surveyed in real metres. 144 campus buildings plus the surrounding neighbourhood, 66 named.
* Heights: OpenStreetMap floor counts where they exist (for example TT 7, SJT 9, PRP 8 floors); other heights are estimates.
* Look: every building has its own exterior paint and roof tone. The Dr. M.G.R Block follows its front photo: cream wings with
  arched roofline gables, the central block with three tall arched windows, pediment and flag, the 'Dr.M.G.R BLOCK' porch,
  and the fountain plaza with its lawn, black granite fountain walls and orange pebble beds. Its tower faces the Main Gate.
  The Main Gate follows its photos: two slim stone towers with square openings, the brown sliding gate on the exit lane,
  and the stone monolith with the VIT logo, 'VIT UNIVERSITY' and 'VELLORE INSTITUTE OF TECHNOLOGY'. Exteriors only.
* Checks: no building touches a road (0 m²), no buildings overlap (0 m²),
  no lawn/parking/lake area is on a road, and a live check confirms no vehicle, student, pole, lamp, tree or parked car is inside a building.

## Views (keys 1-7)
1. **Orbit**: drag to rotate, right-drag or Shift-drag to pan, wheel to zoom
2. **Street**: WASD walk, Shift run, Space jump, drag (or click to lock the mouse) to look, V first or third person
3. **Fly**: WASD, E/Space up, Q/C down, Shift fast, wheel sets speed
4. **Drive**: W/S throttle and brake, A/D steer, Space handbrake, Shift boost, R reset
5. **Follow**: chase a random vehicle
6. **Cinematic**: automatic flyover
7. **Signals**: a CCTV-style live feed from every approach of a signalised junction. Use ◀ ▶ (or click a signal dot on the minimap) to jump between the 27 signalised junctions.

Click the minimap to teleport. Esc returns to Orbit.

## Physics & swimming
* **Drive (4):** bicycle-model car physics — engine power and traction limits, aero drag and rolling resistance, tyre grip that saturates (understeer/oversteer), load transfer, **Space** handbrake drifts, less grip in **Rain**, body pitch/roll on suspension, bumps over speed breakers, crash bounce with camera shake, skid marks, and heavy drag if you drive into VIT Lake.
* **Traffic:** cars dip under braking and roll in turns; bikes and scooters lean into corners.
* **Street (2):** walking has momentum. Walk into **VIT Lake** and you wade deeper until you swim — front crawl while moving (**Shift** for faster strokes), treading water when idle, with ripples on the surface.

## Recording junction videos
In **Signals** view, click **⏺ Record all directions** to capture a short downloadable video of live traffic for
each approach of the junction currently on screen (one .webm file per direction, e.g. north/south/east/west).
The view switches briefly to a full-screen single-camera shot per direction while recording, then a download
link for each finished clip appears under the record button. Needs a browser that supports `MediaRecorder` and
`canvas.captureStream` — current Chrome, Edge and Firefox all do.

## SUMO
The `sumo/` folder has the same network for SUMO. See `sumo/README.md`.
