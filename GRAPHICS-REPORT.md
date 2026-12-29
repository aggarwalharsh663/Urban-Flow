# Graphics overhaul: report (26 December 2026)

Pictures: `graphics-before-after.jpg` (left old, right new) and `graphics-cars.jpg` in this folder.

## 1. Changed files

- `vit_sim/index.html`: uses the new graphics layer, light presets, gliding camera, new cars and paint packs
- `vit_sim/weather.js`: Cloudy weather, road mirror matched to the new picture, lens shader prepared during loading
- `vit_sim/urbanflow_bridge.js`: the app starts on Medium
- `vit_sim/assets/vehicles.bin`, `blender/vehicles.blend`: new vehicle models
- `blender/build_vehicles.py`, `blender/mesh_kit.py`, `blender/Rebuild 3D Assets.bat`
- `VIT-DEMO.md`

## 2. New files and dependencies

- `vit_sim/graphics.js`. **No new dependency.** The old code tried to fetch the post effects from the internet; that is gone. The graphics work offline. Only the pictures of the street and satellite maps need the internet.

## 3. How it is built

One file, `graphics.js`, holds four parts: the materials, the picture steps, the car reflections and the three levels. Medium and Ultra draw a high-range picture, add corner shading and glow, and convert it to screen colours once. Low draws directly. The junction-camera pictures used for counting skip the picture steps.

## 4. What is real and what is an approximation

| Requested | Result |
|---|---|
| Material noise (layered, warped) | Done for roads, pavements, walls, ground, leaves, car paint |
| Physically based materials | Done; car paint has a colour layer with metal flakes under clear lacquer |
| Ambient occlusion | Done (GTAO), at half size, fades out with distance and fog |
| Soft shadows | Done (PCF soft); they fade at the edge of the shadow area |
| Light through leaves | Approximation, leaves and grass only |
| Car reflections | Approximation: one picture of the surroundings near the camera, shared by all cars. Cars do not reflect each other |
| Building windows | Reflect the sky only, not other buildings |
| Wet roads | Mirror image of the scene, puddles, ripples, spray (Medium, Ultra) |
| Weather | Clear, Cloudy, Light rain, Heavy rain, Monsoon, Fog, Dense fog, with smooth changes |
| Drops on cars | Beads on paint and glass near the camera; no wipers |
| Tone mapping | ACES and sRGB, applied once |
| Light presets | Morning, Afternoon, Evening, Night, Overcast |
| Cars | 23 models (7 new) with smooth bodies, 12 paint choices (6 new) |

## 5. Speed

Measured in Chrome at 1600 x 900 on this laptop (RTX 4050, charger connected, other programs open). Frames per second, with the average of the slowest 1 % in brackets. Old High and new Medium are the mean of two runs each, alternating; Ultra and Low are one run.

| View | Old High | New Low | New Medium | New Ultra |
|---|---|---|---|---|
| Car park | 29 (20) | 39 (19) | 30 (15) | 27 (15) |
| Street | 30 (24) | 39 (14) | 34 (23) | 31 (18) |
| From above | 30 (21) | 43 (21) | 32 (22) | 29 (22) |
| Heavy rain | 16 (10) | 40 (28) | 20 (13) | 18 (10) |
| Night | 27 (22) | 45 (35) | 31 (22) | 30 (17) |

Separate drawing orders per frame in the street view: old 1,149, Low 845, Medium 1,012, Ultra 1,027. Triangles there: 1.76, 1.16, 1.85 and 1.87 million. Browser memory: about 100 to 180 MB in all versions.

The processor is the limit here, not the graphics chip. In a separate check inside the app, Medium ran at 47 to 56 frames per second when little else was running. **On battery everything is two to four times slower**, in the old version too.

## 6. Tests

- Counting: 90 % count accuracy on 80 camera pictures (91 % before; the difference is within chance).
- In the app: 3 modes, ambulance, 5 camera failures and repairs, drawing a counting area: all passed.
- Every light preset, weather, paint pack, level and view was switched: no errors. No vehicle, person, pole, lamp or tree stands inside a building.
- Backend: 320 tests passed, 1 skipped, 1 failed (`test_thread_configuration_happens_centrally`, which failed before this work too).

## 7. Remaining limits

- The first start is the slowest because the browser prepares the shaders (about 10 s on the charger, up to a minute on battery).
- Changing the level holds the picture for a few seconds.
- The seven new car models were not in the training pictures of the counting model.
- The simulation is still not photo-real: people, trees and signs are simple models.

## 8. How to run

Double-click `Start VIT Demo.bat`. It uses port 8000, so close other programs that use that port first. For the simulation alone, use `vit_sim/start.bat`.
