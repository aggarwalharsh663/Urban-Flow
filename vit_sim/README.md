# VIT Vellore Campus - 3D Traffic Sim

Extract the entire ZIP. Double-click start.bat on Windows with Python 3.7+ or Node.js installed. Keep the server window open. Press Ctrl+C there when finished. Each launch gets a fresh loopback port, so browser storage such as saved signal layouts on the old port does not carry over automatically. To reuse the original origin, stop your old server first and run python -m http.server 8080 --bind 127.0.0.1 in this folder and open http://localhost:8080/.

Standalone mode starts on Low with a 921,600-pixel rendering budget. Medium, High and Ultra retain the richer effects. UrbanFlow and synthetic modes keep their previous startup profile. The FPS readout uses elapsed time. Routing now caches shortest paths by origin for the static road network.

## v5.0 rendering guide

Open Rendering_checks.html locally for paired captures and measurements. Choose Graphics in the existing dock. Press F8 once to sample 300 frames after a warm-up frame. F8 closes the display or cancels an active run. Keep the view, weather and quality constant during the sample. The frame meter reports mean FPS from elapsed time and 1% low FPS from the slowest three frame times. It counts render calls and triangles submitted across passes during the main render, including reflections and post-processing. It does not measure GPU time, VRAM or texture bytes. Avoid profiling while switching views or recording video.

| Profile | Directional shadow | Occlusion | Wet mirror width | Rain count |
| --- | --- | --- | --- | --- |
| Low | Contact shading only | Static map and vehicle patches | Sky only | 32% |
| Medium | 1536 PCF soft | 2 slices × 2 steps | 32% | 60% |
| High | 2048 PCF soft | 2 × 3 | 44% | 82% |
| Ultra | 4096 PCF soft | 3 × 5 | 56% | 100% |

Mirror resolution also follows adaptive resolution. Medium through Ultra use the existing depth-based GTAO approximation, bilateral blur, HDR bloom and adaptive scaling. Low stays on the direct ACES output path for compatibility. The game still starts in Low in standalone mode. The original High profile and its programmatic key remain available. Select Medium first when testing shadows on a laptop.

### Files changed from v4.8

- index.html connects the existing graphics manager to building footprints, palms and trees. It adds the Medium option, lighting and cloud adjustments, light-space shadow snapping, revised physical paint parameters, wheel contacts, driver spray, exponential chase camera smoothing and the F8 meter.
- graphics.js adds a startup contact-shading atlas and a packed 256-square surface texture encoding two slope components, roughness variation and cavity detail. It changes asphalt edge deposits, wall and terrain response, paint flakes, rubber, alloy, foliage transmission, occlusion stability and linear-light colour grading. The shared vehicle probe captures at most one cube face per frame, followed by PMREM filtering. Its first local result needs six eligible frames. Sky environment lighting remains available during capture.
- weather.js changes droplet blending, tyre spray, accumulation and drying, altitude-dependent fog and the reflection pass. Wet road reflections use a linear half-float target and are composited before ACES. The separate CCTV lens path is preserved. Quality changes no longer snap weather to its target.
- README.md contains this guide. Rendering_checks.html is a new, optional standalone report with embedded images.

No runtime dependencies were added. The simulation uses bundled Three.js r160. The two added textures use about 16.3 MiB combined if stored as RGBA8 including mipmaps, excluding CPU copies, allocation overhead and alignment. This is a size estimate. The contact atlas approximates ground-level darkening. Foliage uses thin-surface backlighting. No full light transport, new compression decoder or per-vehicle reflection cameras were added. Driver spray follows vehicle speed. Lens droplets remain a CCTV effect because Drive uses an external chase camera.

### Validation scope

- The Node scene harness used real Three.js geometry with a stub renderer. It checked all 16 player selections, finish packs, camera modes, junction and CCTV logic, fixed, actuated and ambulance traffic modes, parked impacts and reversing, all seven weather presets, fog progression, retained puddles, the F8 formula and graphics fallback after an intentionally injected probe failure.
- Chromium with SwiftShader was used separately for WebGL checks. Startup servers were verified on Linux with Python and Node. The Windows batch file and simulation bridges remain unchanged. Online map tiles still require internet as before.
- No changes to car counts, the vehicle binary, campus layout, routing, parking geometry or traffic configuration. Visible traffic still depends on simulation activity.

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

## V4.6 fountains

The Main Building and library fountains use curved streams, moving highlights, falling droplets and expanding ripples. Low quality halves the nearby spray count. Spray stops beyond 85 metres and ripples stop beyond 110 metres. These are visual effects and do not affect driving or collisions.

## V4.7 landmarks and car detailing

Main Gate uses the supplied entrance photo for the white panel finish, slotted pylons and curved side walls. Parts that conflict with existing roads or buildings are skipped. Technology Tower uses the [VIT front photograph](https://vit.ac.in/AISC-2023/assets/img/tt.jpg), [entrance photograph](https://files.yappe.in/place/full/vellore-institute-of-technology-4223789.webp) and [wide elevation](https://media.edexlive.com/edexlive/import/2019/9/16/original/TT_FINAL_PHOTO_27-12-2007.jpg) as visual references. The facade is locally drawn and scaled to individual floors. Rear and side geometry are estimates. No AI texture is used.

Drive mode includes Cyberster soft-top shading, M5 exhaust outlets, BMW lighting details, G-Class lamp outlines and Scorpio-N and Fortuner grille trim. The underlying vehicle bodies remain approximations.

## V4.8 campus access and parking

Drive mode checks parked vehicle footprints at each physics substep, including reverse and steering. Parked vehicles stay stationary. This is a contact stop, with no damage model. The motorcycle lot uses OpenStreetMap way 1548815395. Individual parking slots and occupancy are simulated.

The 18 additional access ways appear in the 3D world, minimap and map overlay. They use mapped centre lines with estimated widths of 4.2 or 5.4 metres. The through-traffic and SUMO routing networks are unchanged. Road 1540173553 is excluded because its centre line intersects the simulated R Block. Just Bake now occupies the building containing its mapped point. Other outlets with point data only have markers rather than invented building shapes. Campus business listings may change.

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The derived map arrays in index.html (accessWays, shopPins, Bike Parking) are available under ODbL. The coordinate conversion is in toGeo. Each identifier can be checked at https://www.openstreetmap.org/way/ID or https://www.openstreetmap.org/node/ID.

Added way IDs: 89210995 89212793 89215252 89221515 412303849 1117411989 1542846679 1543114455 1543114456 1543114457 1543114460 1549529386 1549529389 1549728994 1550345549 1556052408 1546010821 1546010822

Technology Tower is 22% taller in this version. The Main Gate sign tower rises to about 24 m including its cap. Both heights are visual estimates. The gate openings and trim were adjusted without scaling the ground-level guard rooms.
