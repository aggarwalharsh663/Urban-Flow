# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Urban Flow - pick good training frames from real camera videos.

Usage (double-click "Extract frames.bat" or run in a terminal):
    python extract_frames.py <folder-with-videos-or-one-video> [--every 1.0] [--max 150] [--out frames]

What it does for every video:
  * takes a frame every --every seconds (default 1.0)
  * throws away blurry frames and frames almost identical to the previous kept one
  * keeps at most --max frames per video, spread evenly over the whole video
Output: frames/<video-name>/<video-name>_000123.jpg  (full resolution, no resizing)
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

EXT = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm"}


def sharpness(gray):
    return cv2.Laplacian(gray, cv2.CV_64F).var()


def pick(video, out_dir, every, max_frames):
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        print(f"  cannot open {video.name}")
        return 0
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(fps * every)))
    cands = []                       # (frame_index, sharpness)
    small_prev = None
    idx = 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if idx % step == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(g, (96, 54)).astype(np.float32)
            diff = 999.0 if small_prev is None else float(np.abs(small - small_prev).mean())
            if diff >= 2.0:          # skip near-identical frames
                cands.append((idx, sharpness(g)))
                small_prev = small
        idx += 1
    cap.release()
    if not cands:
        return 0
    sharp_cut = np.percentile([s for _, s in cands], 20)   # drop the blurriest 20 %
    cands = [c for c in cands if c[1] >= sharp_cut]
    if len(cands) > max_frames:      # spread evenly over the video
        sel = np.linspace(0, len(cands) - 1, max_frames).round().astype(int)
        cands = [cands[i] for i in sorted(set(sel))]
    want = {i for i, _ in cands}
    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video))
    idx = saved = 0
    while want:
        ok = cap.grab()
        if not ok:
            break
        if idx in want:
            ok, frame = cap.retrieve()
            if ok:
                cv2.imwrite(str(out_dir / f"{video.stem}_{idx:06d}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
                saved += 1
            want.discard(idx)
        idx += 1
    cap.release()
    return saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("--every", type=float, default=1.0)
    ap.add_argument("--max", type=int, default=150)
    ap.add_argument("--out", default="frames")
    a = ap.parse_args()
    src = Path(a.source)
    vids = [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.suffix.lower() in EXT)
    if not vids:
        print("no videos found in", src)
        sys.exit(1)
    total = 0
    for v in vids:
        n = pick(v, Path(a.out) / v.stem, a.every, a.max)
        print(f"{v.name}: kept {n} frames")
        total += n
    print(f"done - {total} frames in {Path(a.out).resolve()}")


if __name__ == "__main__":
    main()
