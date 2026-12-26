# VIT campus live demo

1. Double-click `Start VIT Demo.bat`. The browser opens at the **VIT live** section. Keep the black window open.
2. Let the campus load. All 28 junctions run on fixed timers, and road colours show the queues.
3. After 30 simulated seconds of measuring, **Turn on Urban Flow** becomes available. Click it.
4. Every light is now set by the app. The numbers below the campus compare both modes.
5. Click a junction name in the table to fly to it. **Signals** in the simulation shows its cameras.

Use **Full screen** when presenting, and load the page once beforehand because the first load is the slowest.

## How it connects

- `vit_sim/urbanflow_bridge.js` reports the traffic at every approach and applies the app's decisions.
- `frontend/src/components/urbanflow/VitLive.jsx` is the app panel with the switch.
- `POST /api/vit/control` (`backend/services/vit_controller.py`) decides every light, using the app's own green-time planner.
- The simulation enforces 5 s minimum green, 3 s yellow and 1 s all-red. If the app stops answering, the lights return to fixed timers.
- Vehicle counts come from the simulation's road detectors, not from YOLO camera analysis.

After editing `vit_sim/index.html`, restart the backend. After changing the map itself, also delete `vit_sim/campus_mask.bin`.

## Realistic graphics (Blender)

The vehicles, building walls, pavements and roads are made in Blender. The sources are in the `blender` folder:

- `Open Models in Blender.bat` opens all 22 vehicles (`vehicles.blend`).
- `Rebuild 3D Assets.bat` rebuilds everything into `vit_sim/assets` (about 3 minutes). It overwrites the `.blend` files, so make lasting changes in the `.py` files.
- Blender itself is not copied here; the scripts use the one installed on the PC. The demo runs without Blender.

Each vehicle has three detail levels, chosen by distance. The simulation starts in clear morning light.
To compare with the original graphics, open `http://127.0.0.1:8000/vit-sim/index.html?urbanflow=1&classic=1`.

## Rain and camera blur

The bottom row of the simulation menu has three controls:

- **Weather**: Dry, Light rain, Heavy rain, Monsoon, Fog, Dense fog. In rain the road gets wet and dark, puddles reflect the scene, wheels throw up spray and distant buildings fade into haze. In fog you can see about 150 m, in dense fog about 70 m.
- **Camera**: what is on the camera glass. Choose clear, water drops, running water, fogged, out of focus, dirty, or "follows the weather". Choosing one opens the junction cameras (Signals view), because the effect belongs to cameras and not to the view from above.
- **Blur**: how strong the camera effect is.

Good moment for a presentation: turn Urban Flow on, choose Monsoon, then "Camera: follows the weather".

The live junction counts come from the simulation itself, so they do not change with rain or blur. The rainy camera pictures are for training and testing the detection model.

Graphics start on Low, which has no mirror reflections on the road. High adds them.

The rain artwork is made in Blender (`blender/build_rain.py`, `rain_drops.blend`, `rain_splash.blend`, `rain_spray.blend`). The effects are in `vit_sim/weather.js`.

## Vehicle detection model

`Start VIT Demo.bat` uses `backend/urbanflow_vit_weather.pt`, trained on 24 December 2026 with simulation pictures in dry, night, rain and fog. Every other way of starting Urban Flow uses the standard model `yolov8s.pt`, which is better on real photos.

Measured on simulated junctions that were not used for training, at 1280 px, moving vehicles within 50 m of the camera:

| Condition | Vehicles found | Average count error per picture |
|---|---|---|
| Dry, day | 97% | 0.38 |
| Dry, night | 98% | 0.35 |
| Heavy rain, day | 92% | 0.58 |
| Monsoon, night | 58% | 3.12 |
| Fog, morning | 98% | 0.27 |
| Fog, night | 88% | 0.97 |

These are simulation results, not real-road accuracy. On real photos the new model found fewer vehicles than the standard one. It cannot be relied on for monsoon at night.

The older `urbanflow_vit_sim.pt` is kept as a backup.
