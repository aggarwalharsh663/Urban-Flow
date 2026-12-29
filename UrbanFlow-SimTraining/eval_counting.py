# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Urban Flow - test the real counting pipeline on the held-out simulation junctions.

Runs the app's own video analysis (backend/services/video_tracker.py) on every held-out test video,
once with the stock model and once with the new model, and compares the vehicle count with the
simulator's ground truth.  Run on the laptop that has Urban Flow installed:
    python eval_counting.py  [path\\to\\urbanflow_sim_trained.pt] [--sha256 <checksum>]
A case PASSES when  clearly-visible vehicles <= app count <= vehicles actually present.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent
BACKEND = Path(os.environ.get("URBANFLOW_BACKEND", Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Urban Flow" / "backend"))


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


def truth_counts(junction, side):
    frames = json.loads((KIT / "data" / junction / "truth.json").read_text())[side]
    seen, every = {}, set()
    for fr in frames:
        for v in fr:
            if v["lane"] and v["d"] <= 60:
                every.add(v["id"])
                if v["vis"] >= 0.25 and v["box"][3] - v["box"][1] >= 10:
                    seen[v["id"]] = seen.get(v["id"], 0) + 1
    return sum(c >= 5 for c in seen.values()), len(every)


def worker(mode, weights, expected):
    env = os.environ
    env["URBANFLOW_CAMERA_GEOMETRY"] = str(KIT / "geometry_sim.json")
    env["URBANFLOW_ZONE_BORDER_MARGIN"] = "0"
    env["URBANFLOW_MIN_SAMPLE_FPS"] = "4"      # tuned settings for simulation videos
    env["URBANFLOW_MIN_BOX_PX"] = "0"
    env["URBANFLOW_MIN_BOX_FLOOR"] = "4"
    env["URBANFLOW_EDGE_ASPECT"] = "9"
    if mode == "new":
        env["YOLO_MODEL_PATH"] = str(weights)
        env["CUSTOM_TRUSTED_MODEL_SHA256"] = expected
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    from services.video_tracker import analyse_directional_video_clip
    res = {}
    for j in (KIT / "val_junctions.txt").read_text().split():
        for side in ("north", "south", "east", "west"):
            out = KIT / "eval_out" / mode / j
            out.mkdir(parents=True, exist_ok=True)
            r = analyse_directional_video_clip(KIT / "data" / j / f"{side}.mp4", side.capitalize(), out)
            vis, present = truth_counts(j, side)
            res[f"{j}-{side}"] = [r["metrics"]["unique_vehicles"], vis, present]
            print(mode, j, side, res[f"{j}-{side}"], flush=True)
    (KIT / f"eval_{mode}.json").write_text(json.dumps(res))


def summary(name):
    r = json.loads((KIT / f"eval_{name}.json").read_text())
    ok = sum(v <= c <= p for c, v, p in r.values())
    w1 = sum(v - 1 <= c <= p + 1 for c, v, p in r.values())
    over = sum(c > p for c, v, p in r.values())
    under = sum(c < v for c, v, p in r.values())
    return (f"{name:6s}: {ok}/{len(r)} pass, {w1}/{len(r)} within 1 vehicle, over-counted {over}, "
            f"under-counted {under}, total counted {sum(x[0] for x in r.values())} "
            f"vs {sum(x[1] for x in r.values())}-{sum(x[2] for x in r.values())} real")


if __name__ == "__main__":
    expected = take_checksum()
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "", expected)
        sys.exit(0)
    weights = Path(sys.argv[1]) if len(sys.argv) > 1 else KIT / "result" / "urbanflow_sim_trained.pt"
    if not weights.is_file():
        sys.exit(f"Model not found: {weights}")
    check_model(weights, expected)
    lines = []
    for mode in ("stock", "new"):
        print(f"--- running {mode} model ---", flush=True)
        subprocess.run([sys.executable, str(Path(__file__)), "--worker", mode, str(weights), "--sha256", expected], check=True)
        lines.append(summary(mode))
    txt = "Counting test on held-out simulation junctions (pass = visible <= count <= present)\n" + "\n".join(lines)
    (KIT / "counting_report.txt").write_text(txt)
    print("\n" + txt)
