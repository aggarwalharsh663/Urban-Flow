# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Export 4 incoming-approach MP4 test clips from VIT_Campus_Sim_Copy to test_clips in this folder."""
import asyncio
import base64
import json
import os
import subprocess
import threading
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import websockets

ROOT = Path(__file__).resolve().parents[1]
SIM_COPY = ROOT / "VIT_Campus_Sim_Copy"
OUT_DIR = ROOT / "VIT_SimTraining_Exact" / "test_clips"
EDGE_PROFILE = Path(os.environ.get("TEMP", r"C:\Temp")) / "vit_clips_export_profile"


class QuietHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SIM_COPY), **kwargs)

    def log_message(self, format, *args):
        pass


def find_edge():
    for p in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if os.path.isfile(p):
            return p
    raise FileNotFoundError("msedge.exe not found")


async def cdp(ws, mid, method, params=None):
    mid[0] += 1
    cid = mid[0]
    await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
    while True:
        d = json.loads(await ws.recv())
        if d.get("id") == cid:
            if "error" in d:
                raise RuntimeError(d["error"])
            return d.get("result", {})


async def js(ws, mid, expr):
    r = await cdp(ws, mid, "Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
    if "exceptionDetails" in r:
        raise RuntimeError(r["exceptionDetails"])
    return r.get("result", {}).get("value")


async def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    EDGE_PROFILE.mkdir(parents=True, exist_ok=True)

    srv = ThreadingHTTPServer(("127.0.0.1", 8091), QuietHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    edge = find_edge()
    proc = subprocess.Popen(
        [
            edge,
            "--headless=new",
            "--enable-webgl",
            "--ignore-gpu-blocklist",
            "--remote-debugging-port=9224",
            f"--user-data-dir={EDGE_PROFILE}",
            "--window-size=1280,720",
            "http://127.0.0.1:8091/",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = None
        for _ in range(30):
            await asyncio.sleep(0.5)
            try:
                with urllib.request.urlopen("http://127.0.0.1:9224/json/list", timeout=2) as r:
                    for t in json.loads(r.read().decode()):
                        if "127.0.0.1:8091" in t.get("url", "") and t.get("webSocketDebuggerUrl"):
                            ws_url = t["webSocketDebuggerUrl"]
                            break
                if ws_url:
                    break
            except Exception:
                pass
        if not ws_url:
            raise RuntimeError("No CDP target on 9224")

        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024, ping_interval=None) as ws:
            mid = [0]
            await cdp(ws, mid, "Runtime.enable")
            for _ in range(60):
                if await js(ws, mid, "Boolean(window.__ufSim && window.__ufSim.getVehCount() > 0)"):
                    break
                await asyncio.sleep(0.5)

            nJ = await js(ws, mid, "window.__ufSim.ensureSignals()")
            await asyncio.sleep(3.0)

            # Pick the busiest junction among the placed signals
            best_j = await js(
                ws,
                mid,
                """(() => {
                    const nJ = Math.min(window.__ufSim.getTlsCount(), 16);
                    let bestJ = 0, bestBoxes = -1;
                    for (let j = 0; j < nJ; j++) {
                        let cnt = 0;
                        for (let a = 0; a < 4; a++) {
                            const s = window.__ufSim.captureIncomingSample(j, a, 1280, 720);
                            if (s && s.boxes) cnt += s.boxes.length;
                        }
                        if (cnt > bestBoxes) { bestBoxes = cnt; bestJ = j; }
                    }
                    return {bestJ, bestBoxes};
                })()""",
            )
            j_idx = best_j["bestJ"]
            print(f"Selected busiest junction index={j_idx} (initial boxes={best_j['bestBoxes']})", flush=True)

            dirs = ["North", "South", "East", "West"]
            writers = {
                d: cv2.VideoWriter(str(OUT_DIR / f"{d}.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (1280, 720))
                for d in dirs
            }
            counts = {d: set() for d in dirs}

            # Capture 50 frames (5 seconds at 10 fps) across all 4 approaches simultaneously
            for f in range(50):
                for a, d in enumerate(dirs):
                    res = await js(
                        ws,
                        mid,
                        f"window.__ufSim.captureIncomingSample({j_idx}, {a}, 1280, 720)",
                    )
                    if res and res.get("dataUrl"):
                        b64 = res["dataUrl"].split(",", 1)[1]
                        arr = np.frombuffer(base64.b64decode(b64), dtype=np.uint8)
                        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                        if img is not None:
                            writers[d].write(img)
                await asyncio.sleep(0.1)

            for d, w in writers.items():
                w.release()
                p = OUT_DIR / f"{d}.mp4"
                print(f"SAVED {p} ({p.stat().st_size} bytes)", flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
        srv.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
