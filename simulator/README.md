# TRAFFIC COMMAND: Urban Flow

A playable 3D GTA-inspired urban traffic simulation and intelligent signal-control game.

## Quick Start

```bash
python main/game.py
```

The game launches a local server at `http://127.0.0.1:8765` and opens automatically in your browser, already signed in. The link works once; `python main/game.py --link` prints another one while the server runs, and `--link --role viewer` prints one that can only watch. Recordings older than 30 days are deleted when a new one is saved; see `SECURITY.md` in the main folder to change this.

## Controls
- **WASD**: Move / Pan (Overhead mode)
- **Mouse**: Look around (click canvas to lock pointer)
- **Shift**: Sprint / Fast pan
- **Space**: Jump / Ascend (Free-fly mode)
- **1 / 2 / 3 / 4**: Switch cameras (3rd Person, 1st Person, Free-Fly, Top-Down Traffic Control)
- **E**: Interact / Toggle intersection signal
- **P**: Pause / Resume
- **+ / -**: Adjust simulation speed (`0.25x` to `10x`)
- **R**: Restart scenario
- **Esc**: Scenarios menu

## Architecture
- `main/game.py` — HTTP server, REST API, and 30 Hz simulation loop
- `traffic/` — Vehicle classes, 4-intersection corridor routing, IDM collision avoidance, traffic generator
- `signals/` — 12-movement conflict checker, Fixed, Adaptive, and Coordinated Green-Wave controllers
- `emergency/` — Single and Two-Ambulance conflict-safe emergency preemption
- `simulation/` — Scenario manager (9 scenarios + custom builder), metrics tracker, replay buffer
- `sumo/` — SUMO / TraCI connector and corridor `.sumocfg` generator
- `dashboard/` — Results summary formatter
- `web/` — Three.js 3D GTA-style city, procedural vehicles, player controller, and HUD
