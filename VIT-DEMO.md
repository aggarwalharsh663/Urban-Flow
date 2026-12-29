# VIT campus live demo

1. Double-click `Start VIT Demo.bat`. The browser opens at the **VIT live** section, already signed in. Keep the black window open. If the page asks you to sign in, double-click the file again.
2. Let the campus load. All 28 junctions run on fixed timers, and road colours show the queues.
3. After 30 simulated seconds of measuring, **Urban Flow on** becomes available. Click it.
4. Every light is now set by the app. The numbers below the campus compare both modes.
5. Click a junction name in the table to fly to it. **Signals** in the simulation shows its cameras.

Use **Full screen** when presenting, and load the page once beforehand because the first load is the slowest.

## How it connects

- `vit_sim/urbanflow_bridge.js` reports the traffic at every approach and applies the app's decisions.
- `frontend/src/components/urbanflow/VitLive.jsx` is the app panel with the switch.
- `POST /api/vit/control` (`backend/services/vit_controller.py`) decides every light, using the app's own green-time planner.
- The simulation enforces 5 s minimum green, 3 s yellow and 1 s all-red. If the app stops answering, the lights return to fixed timers.
- A road where nobody is seen still gets a turn after about 90 s of red, because a camera can miss a bike.
- Vehicle counts come from the simulation's road detectors, not from YOLO camera analysis.

**Use the weather model for the camera panel:** the count accuracy below was measured with `Start VIT Demo.bat`. The normal start and the desktop app use the India model, which was not measured on these 80 pictures.

## The three modes

- **Fixed timers**: lights ignore the traffic. This is the starting point for the comparison.
- **Watch only**: Urban Flow writes down what it would do and changes no light. **Download suggestions** saves the list as a CSV file. Use this mode first for a pilot at VIT.
- **Urban Flow on**: the app sets the lights.

## What a camera counts

Each camera hangs at the traffic light and looks at the vehicles waiting in front of it. Only vehicles on that road's own lanes, up to 30 m behind the stop line, are counted. Parked vehicles, the footpath, the opposite side and other roads are left out. **Count from the light** in the Cameras panel shows it on a picture: green boxes are counted, red boxes are left out.

Measured on 26 December 2026 with 80 camera pictures of the simulation in its new graphics, through the app itself: 208 vehicles counted where 207 were waiting, **90 % count accuracy**. 75 % of the pictures were exactly right and 99 % were right or one off. The app also ignored 250 detected vehicles outside the counting area.

| Condition | Count accuracy (20 pictures each) |
|---|---|
| Day | 90 % |
| Night | 87 % |
| Heavy rain | 89 % |
| Fog | 93 % |

Some of these junctions were also used for training, so expect less on new ones (an earlier test on unseen junctions, up to 50 m, gave 85 %). None of this has been measured on real roads.

For a real camera, open **Counting area of a real camera** in the Analysis section, open one of its pictures, click the corners of the road, test the count and save. Video analysis for that direction then counts only inside the area. The areas are kept in `backend/camera_geometry.json`.

## When a camera fails

The app checks one camera about every 1.5 seconds. Two bad pictures in a row (no picture, frozen, covered, too dark or too blurred) are a fault: an alert appears and **only that junction** goes back to fixed timings. Three good pictures in a row bring it back. With 28 junctions one round takes a few minutes, so a new fault at an unchecked camera can take that long to be noticed. A real installation needs one check per camera every few seconds.

Try it: choose a camera, choose a failure, **Break this camera**, then **Repair all**.

A very smooth or blurred picture is recognised, but a camera that was turned to the wrong side is not.

## Ambulance

**Send ambulance** sends one through the campus. With Urban Flow on, the lights up to 220 m ahead turn green for it. If it is stuck, the other roads get a turn after 90 s. The simulation tells the app where the ambulance is. The camera model does **not** recognise ambulances, so a real installation needs a GPS signal from the vehicle or a separately trained model.

## Proof report

The table at the bottom of the live section compares fixed timers and Urban Flow in the simulation. **Download report** gives a page to print, with the limits of the test. The numbers are from 26 December 2026. The measuring scripts are not part of this project, so the numbers cannot be checked with it.

After editing `vit_sim/index.html`, restart the backend. If you change the map data (`const D`), the page notices that `vit_sim/campus_mask.bin` no longer fits and works it out again, which makes each start slower.

## Realistic graphics (Blender)

The vehicles, building walls, pavements and roads are made in Blender. The sources are in the `blender` folder:

- `Open Models in Blender.bat` opens all 29 vehicles (`vehicles.blend`).
- `Rebuild 3D Assets.bat` rebuilds everything into `vit_sim/assets` (about 6 minutes, longer on battery). It overwrites the `.blend` files, so make lasting changes in the `.py` files.
- Blender itself is not copied here; the scripts use the one installed on the PC. The demo runs without Blender.

Each vehicle has three detail levels, chosen by distance. The simulation starts in clear morning light.

### Graphics settings

Choose the level in the simulation menu. It changes at once, without reloading.

| Level | What it does |
|---|---|
| Low | Fastest. No shadows, no road reflections, light surface detail |
| Medium | Soft shadows, corner shading, glow, wet-road reflections, cars reflect their surroundings |
| Ultra | The same with sharper shadows, finer shading and sharper car reflections |

The app starts on Medium. If the computer is too slow, it lowers the picture size and then changes to Low by itself, unless you chose a level yourself. Plug in the charger for presentations: on battery the laptop is much slower.

- **Light…** changes smoothly to morning, afternoon, evening, night or overcast (full simulation only, not inside the app).
- **Cars** has 12 paint packs. "Mixed Street" gives every car model its own finish.
- There are 23 car models, among them a black and yellow taxi, a van, a pickup, an estate and small cars.
- Everything works without internet. The code is in `vit_sim/graphics.js`.

To compare with the original graphics, open `http://127.0.0.1:8000/vit-sim/index.html?urbanflow=1&classic=1`.

## Rain and camera blur

The bottom row of the simulation menu has three controls:

- **Weather**: Clear, Cloudy, Light rain, Heavy rain, Monsoon, Fog, Dense fog. In rain the road gets wet and dark, puddles reflect the scene, wheels throw up spray and distant buildings fade into haze. In fog you can see about 150 m, in dense fog about 70 m.
- **Camera**: what is on the camera glass. Choose clear, water drops, running water, fogged, out of focus, dirty, or "follows the weather". Choosing one opens the junction cameras (Signals view), because the effect belongs to cameras and not to the view from above.
- **Blur**: how strong the camera effect is.

Good moment for a presentation: turn Urban Flow on, choose Monsoon, then "Camera: follows the weather".

The live junction counts come from the simulation itself, so they do not change with rain or blur. The rainy camera pictures are for training and testing the detection model.

Low has no mirror reflections on the road. Medium and Ultra add them.

The rain artwork is made in Blender (`blender/build_rain.py`, `rain_drops.blend`, `rain_splash.blend`, `rain_spray.blend`). The effects are in `vit_sim/weather.js`.

## Vehicle detection model

`Start VIT Demo.bat` analyses pictures and videos with `backend/urbanflow_vit_weather.pt`, a YOLOv8 model trained on 24 December 2026 with simulation pictures in dry, night, rain and fog. Every other way of starting Urban Flow uses `backend/urbanflow_india.pt`, which was trained for real Indian roads and is much better on real photos. If that file is missing, it uses a standard model (`yolov8s.pt` or the smaller `yolov8n.pt`). On simulation pictures it is about as good, but weaker in monsoon at night (51 % count accuracy).

Measured on simulated junctions that were not used for training, at 1280 px, moving vehicles within 50 m of the camera:

| Condition | Vehicles found | Average count error per picture |
|---|---|---|
| Dry, day | 97% | 0.38 |
| Dry, night | 98% | 0.35 |
| Heavy rain, day | 92% | 0.58 |
| Monsoon, night | 58% | 3.12 |
| Fog, morning | 98% | 0.27 |
| Fog, night | 88% | 0.97 |

These are simulation results, not real-road accuracy. The pictures and the measuring scripts are not part of this project, so the numbers cannot be checked with it. On real photos this model finds far fewer vehicles than the India model. It cannot be relied on for monsoon at night.

The older `urbanflow_vit_sim.pt` is kept as a backup.
