# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Urban Flow - save what the new model sees, so the counting rules can be tuned without re-running it.

Run on the laptop that has Urban Flow installed (Dump detections.bat does this for you):
    python dump_detections.py <model.pt> <folder-with-junction-folders> [more folders ...] [--sha256 <checksum>]
The folder named 'data' is limited to the 8 test junctions in val_junctions.txt.
Each junction folder holds north.mp4 south.mp4 east.mp4 west.mp4.
Result: detections.zip  (small - send it to Claude).
The app's own video-analysis code is run unchanged; only the model's raw boxes are written down.
"""
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parent
BACKEND = Path(os.environ.get("URBANFLOW_BACKEND", Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Urban Flow" / "backend"))
RECORD_CONF = 0.10          # record weak detections too, so the tuning can choose the threshold itself


# The model this kit was made for, the same as in backend/run-backend-sim-trained.bat.
TRUSTED_SHA256 = "ed7fd7f80125dc1a6a7d170d38fa0a7aefc34a3a77d62ff835a17ab5b47d51da"


def take_checksum():
    """--sha256 <checksum> names another model that you trust, for example one that you have just trained."""
    if "--sha256" not in sys.argv:
        return TRUSTED_SHA256
    at = sys.argv.index("--sha256")
    value = "".join(sys.argv[at + 1:at + 2]).strip().lower()
    if len(value) != 64 or set(value) - set("0123456789abcdef"):
        sys.exit("--sha256 needs the 64 characters of a SHA-256 checksum")
    del sys.argv[at:at + 2]
    return value


def check_model(weights, expected):
    """The checksum never comes from the file itself: a replaced file would confirm itself (FL-5)."""
    actual = hashlib.sha256(Path(weights).read_bytes()).hexdigest()
    if actual != expected:
        sys.exit(f"{weights} is not the expected model and was not loaded.\n  expected {expected}\n  found    {actual}\n"
                 "If you have trained it yourself, compare the checksum with result\\report.txt and add: --sha256 <checksum>")


def main():
    expected = take_checksum()
    weights = (Path(sys.argv[1]) if Path(sys.argv[1]).is_absolute() else KIT / sys.argv[1]).resolve()
    dirs = [(Path(a) if Path(a).is_absolute() else KIT / a).resolve() for a in sys.argv[2:]]
    weights_arg = Path(sys.argv[1])
    if not weights_arg.is_absolute():
        weights_arg = KIT / weights_arg
    if not weights.is_file():
        sys.exit(f"Model not found: {weights}")
    check_model(weights, expected)
    env = os.environ
    env["URBANFLOW_CAMERA_GEOMETRY"] = str(KIT / "geometry_sim.json")
    env["URBANFLOW_ZONE_BORDER_MARGIN"] = "0"
    env["YOLO_MODEL_PATH"] = str(weights)
    env["CUSTOM_TRUSTED_MODEL_SHA256"] = expected
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    import cv2
    import numpy as np
    from services import video_tracker as vt
    real_get = vt._get_model
    rec = {"frames": [], "names": None}

    class Recorder:
        def __init__(self, raw): self.raw = raw
        def predict(self, frames, **kw):
            kw2 = dict(kw)
            kw2["conf"] = min(float(kw.get("conf", 0.25)), RECORD_CONF)
            res = self.raw.predict(frames, **kw2)
            for r in res:
                b = r.boxes
                xy = b.xyxy.cpu().numpy() if len(b) else np.zeros((0, 4))
                cf = b.conf.cpu().numpy() if len(b) else np.zeros(0)
                cl = b.cls.cpu().numpy() if len(b) else np.zeros(0)
                rec["frames"].append([[round(float(x), 1) for x in xy[i]] + [round(float(cf[i]), 3), int(cl[i])] for i in range(len(cf))])
                rec["names"] = {int(k): v for k, v in r.names.items()} if rec["names"] is None else rec["names"]
            return res
        def __getattr__(self, n): return getattr(self.raw, n)

    vt._get_model = lambda: Recorder(real_get())
    out_dir = KIT / "detections"
    out_dir.mkdir(exist_ok=True)
    vids = []
    val_file = KIT / "val_junctions.txt"
    only_val = set(val_file.read_text().split()) if val_file.is_file() else None
    for d in dirs:
        for j in sorted(p for p in d.iterdir() if p.is_dir()):
            if d.name == "data" and only_val is not None and j.name not in only_val:
                continue          # the 42 junctions the model trained on are skipped (they would flatter it)
            for side in ("north", "south", "east", "west"):
                if (j / f"{side}.mp4").is_file():
                    vids.append((j.name, side, j / f"{side}.mp4"))
    print(f"{len(vids)} videos", flush=True)
    for k, (j, side, mp4) in enumerate(vids, 1):
        f = out_dir / f"{j}-{side}.json"
        if f.is_file():
            continue
        rec["frames"] = []
        cap = cv2.VideoCapture(str(mp4)); fps = float(cap.get(cv2.CAP_PROP_FPS)); cap.release()
        # sample_fps far above the video's fps = look at EVERY frame, so any lower rate can be replayed later
        vt.analyse_directional_video_clip(mp4, side.capitalize(), KIT / "eval_out" / "dump" / j, sample_fps=1000.0)
        f.write_text(json.dumps({"video": f"{j}/{side}", "native_fps": fps, "names": rec["names"], "frames": rec["frames"]}))
        print(f"[{k}/{len(vids)}] {j} {side}: {len(rec['frames'])} frames", flush=True)
    with zipfile.ZipFile(KIT / "detections.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(out_dir.glob("*.json")):
            z.write(f, f.name)
    print("DONE - send detections.zip to Claude")


if __name__ == "__main__":
    main()
