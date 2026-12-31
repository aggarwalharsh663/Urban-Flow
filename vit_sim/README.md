# VIT Vellore Campus - 3D Traffic Sim

Extract the entire ZIP. Double-click start.bat on Windows with Python 3.7+ or Node.js installed. Keep the server window open. Press Ctrl+C there when finished. Each launch gets a fresh loopback port, so browser storage such as saved signal layouts on the old port does not carry over automatically. To reuse the original origin, stop your old server first and run python -m http.server 8080 --bind 127.0.0.1 in this folder and open http://localhost:8080/.

Standalone mode starts on Low with a 921,600-pixel rendering budget. High and Ultra retain the richer effects. UrbanFlow and synthetic modes keep their previous startup profile. The FPS readout uses elapsed time. Routing now caches shortest paths by origin for the static road network.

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
## Views (keys 1-8)
1. **Orbit**: drag to rotate, right-drag or Shift-drag to pan, wheel to zoom
2. **Street**: WASD walk, Shift run, Space jump, drag (or click to lock the mouse) to look, V first or third person
3. **Fly**: WASD, E/Space up, Q/C down, Shift fast, wheel sets speed
4. **Drive**: W/S throttle and brake, A/D steer, Space handbrake, Shift boost, R reset
5. **Follow**: chase a random vehicle
6. **Cinematic**: automatic flyover
7. **Signals**: a CCTV-style live feed from every approach of a signalised junction. Use ◀ ▶ (or click a signal dot on the minimap) to jump between the 27 signalised junctions.

8. **Map** shows online tiles when connected. The bundled 3D scene works offline.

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

## V4.3 driving

Press 4 and use the controls underneath the speedometer to choose a model, finish and colour. Selecting a colour while Carbon is active returns the finish to OEM. G cycles models and P cycles finishes. High and Ultra keep the detailed traffic meshes visible at longer distances, which can increase GPU load.

## V4 maintenance
 
The loader now reads the bundled UFM1 vehicle meshes and still supports UFM2. Traffic uses distance-based detail. Seven car variants share body geometry with existing models. V4.3 derives axle locations from the tyre meshes for all 13 Drive choices. The electric buggy still uses procedural geometry. To compare the earlier procedural rendering, append ?classic to the index.html URL.

Cloudy now has its own dry overcast setting. SUMO scripts stop on command failures. Run build_and_run before exporting to create campus.net.xml. The browser simulation works without SUMO.

The archive omits the inactive graphics_overhaul.js and unused paver_nrm.jpg. The two earlier upgrade notes are consolidated here. The active rendering code is in graphics.js, weather.js and index.html. Keep campus_mask.bin for UrbanFlow, the two bridge scripts for integrations, and the local libraries, fonts, map icons and license notices in vendor.

## Visual references from earlier releases

V2 exposed additional bundled vehicle variants in Drive and changed the open shuttle body to white. The green stripe is part of the procedural fallback. Vehicles are approximations. The earlier review did not verify individual 360° tour scenes. No external vehicle models were imported.

* https://campustour.vit.ac.in/
* https://vit.ac.in/about/infrastructure/
* https://stage.vit.ac.in/academic-block-geo-tagged-photos
* https://vit.ac.in/files/sustainability-initiatives/Green-Audit-Report-2024-25.pdf
* https://vit.ac.in/files/sustainability-initiatives/Green-Audit-Report.pdf
* https://www.openstreetmap.org/copyright
* https://vit.ac.in/about/infrastructure/main-building
* https://vit.ac.in/academic-blocks-geo-tagged-photos-mgr-block

## V4.4 driving and exterior details

Drive mode adds machined split spokes and original running-light outlines fitted to the bundled meshes. Select Indian 7-seat SUV for the grille accents. Visual references include the [XUV700 gallery](https://www.cars24.com/new-cars/mahindra/xuv700/images/) and [Mahindra equipment list](https://auto.mahindra.com/on/demandware.static/-/Sites-amc-Library/default/dwfdff7e67/X700/Press-release/pdfs/Press-Release-Mahindra-Launches-the-2024-XUV700-Elevating-Sophistication-and-Innovation.pdf). No external model downloads are required.

Each road hump has a rounded 1.6 m profile with a 9 cm peak. These are simulation dimensions. The player wheels sample the surface individually and the car body follows through damped suspension. This simplified model keeps tyres grounded even at high speeds. Other traffic uses an approximate two-axle response.

## V4.5 vehicle update

Drive offers 16 cars including the BMW X5, G-Class and MPV. The default detailed meshes have revised wheel faces. The Cyberster has a curved rear light bar, arrows and diffuser fins. The BMW M5 and X5 have separate grille shapes and slat patterns. Lower detail traffic and classic mode omit these additions.

These are original approximations. Dimensions are nominal body and axle targets, excluding projecting trim. The Defender uses a body length without the spare. The G-Class retains the existing body size with an adjusted wheelbase. Generic vehicles retain their original dimensions. No changes to roads, traffic logic or suspension.

References include the [MG manual](https://mgmotor.scene7.com/is/content/mgmotor/mgselect/en/global/documents/mg-cyberster-manual.pdf), [BMW M5 specifications](https://www.press.bmwgroup.com/global/article/attachment/T0295532EN/430426), [BMW X5 dimensions](https://www.bmw.in/content/dam/bmw/marketIN/bmw_in/brochure%20download/brochureupload/2020/PR69499_INR-CWW-BMW_NSC_X5_SpecSheet_Sept21.pdf.asset.1631529740169.pdf) and [Fortuner specifications](https://tweb.toyotabharat.com/fortuner.html).
