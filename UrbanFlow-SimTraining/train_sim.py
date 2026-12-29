# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Urban Flow - train the vehicle detector on the junction SIMULATION videos.

What it does
  1. Builds a dataset from data/<junction>/<side>.mp4 (frames are decoded from the mp4 files, the same
     pixels the app analyses) with exact box labels from the simulator (truth.json). No auto-labelling.
  2. Fine-tunes YOLOv8 on it. Whole junctions are held out for testing, so the test videos are
     junctions the model never saw.
  3. Compares the stock model with the new model on the held-out junctions and writes report.txt.
  4. Packs result.zip (weights, report, launcher).

Run:
  Google Colab / any NVIDIA GPU :  python train_sim.py            (yolov8m, 960 px, about 40-60 min)
  Laptop CPU                    :  python train_sim.py            (auto-picks a smaller, slower-to-converge setup)
Options: --model yolov8s.pt --imgsz 960 --epochs 40 --step 2
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parent
DATA = KIT / "data"
WORK = KIT / "dataset"
CLS_ID = {"CAR": 2, "BIKE": 3, "BUS": 5, "TRUCK": 7}  # COCO ids, so the app's class handling is unchanged
VEHICLES = [2, 3, 5, 7]
COCO = ("person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign "
        "parking_meter bench bird cat dog horse sheep cow elephant bear zebra giraffe backpack umbrella handbag "
        "tie suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove skateboard surfboard "
        "tennis_racket bottle wine_glass cup fork knife spoon bowl banana apple sandwich orange broccoli carrot "
        "hot_dog pizza donut cake chair couch potted_plant bed dining_table toilet tv laptop mouse remote "
        "keyboard cell_phone microwave oven toaster sink refrigerator book clock vase scissors teddy_bear "
        "hair_drier toothbrush").split()
COCO = [n.replace("_", " ") for n in COCO]


def log(m):
    print(time.strftime("[%H:%M:%S] ") + m, flush=True)


def find_weights(name):
    p = Path(name)
    if p.is_file():
        return str(p)
    for base in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Urban Flow" / "backend", KIT, KIT.parent):
        if (base / p.name).is_file():
            return str(base / p.name)
    return p.name  # not here yet


# The stock models this script may load. The same checksums are in backend/security_config.py.
STOCK_SHA256 = {
    "yolov8n.pt": "f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36",
    "yolov8s.pt": "1f47a78bf100391c2a140b7ac73a1caae18c32779be7d310658112f7ac9aa78a",
    "yolov8m.pt": "5d4a90cdc7a21786cc59cd19778e9eafff836df9e2da32524737c7ee6efe4fe5",
}


def trusted_weights(name, sha256=None):
    """
    Path of a model file whose checksum is right. A .pt file can run code when it is loaded, so it is checked first,
    also after a download (FL-5).
    """
    expected = (sha256 or STOCK_SHA256.get(Path(name).name.lower(), "")).strip().lower()
    if not expected:
        sys.exit(f"The checksum of {name} is not known here. If you trust the file, add: --model-sha256 <its SHA-256>")
    path = find_weights(name)
    if not Path(path).is_file():
        from ultralytics.utils.downloads import attempt_download_asset
        path = attempt_download_asset(path)  # only saves the file (works on Colab)
    if not Path(path).is_file():
        sys.exit(f"Model not found: {name}")
    actual = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if actual != expected:
        sys.exit(f"{path} is not the expected file and was not loaded.\n  expected {expected}\n  found    {actual}")
    return str(path)


def build_dataset(step_train, step_val):
    import cv2
    if WORK.exists():
        shutil.rmtree(WORK)
    juncs = sorted(d for d in DATA.iterdir() if (d / "truth.json").is_file())
    n = {"train": 0, "val": 0}
    val_j = []
    for i, jd in enumerate(juncs):
        split = "val" if i % 6 == 5 else "train"  # every 6th junction is held out completely
        if split == "val":
            val_j.append(jd.name)
        step = step_val if split == "val" else step_train
        truth = json.loads((jd / "truth.json").read_text())
        (WORK / "images" / split).mkdir(parents=True, exist_ok=True)
        (WORK / "labels" / split).mkdir(parents=True, exist_ok=True)
        for side, frames in truth.items():
            cap = cv2.VideoCapture(str(jd / f"{side}.mp4"))
            for fi, objs in enumerate(frames):
                ok, img = cap.read()
                if not ok:
                    break
                if fi % step:
                    continue
                h, w = img.shape[:2]
                lines = []
                for v in objs:
                    if v["cls"] not in CLS_ID or v["vis"] < 0.3:
                        continue
                    x0, y0, x1, y1 = v["box"]
                    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
                    if x1 - x0 < 5 or y1 - y0 < 5:
                        continue
                    lines.append("%d %.6f %.6f %.6f %.6f" % (CLS_ID[v["cls"]], (x0 + x1) / 2 / w, (y0 + y1) / 2 / h,
                                                             (x1 - x0) / w, (y1 - y0) / h))
                name = f"{jd.name}_{side}_{fi:03d}"
                cv2.imwrite(str(WORK / "images" / split / f"{name}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
                (WORK / "labels" / split / f"{name}.txt").write_text("\n".join(lines))
                n[split] += 1
            cap.release()
    names = "\n".join(f"  {i}: {nm}" for i, nm in enumerate(COCO))
    (KIT / "data.yaml").write_text(
        f"path: {WORK.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n{names}\n")
    (KIT / "val_junctions.txt").write_text("\n".join(val_j))
    return n, val_j


def val_metrics(weights, imgsz, device, tag):
    from ultralytics import YOLO
    r = YOLO(str(weights)).val(data=str(KIT / "data.yaml"), imgsz=imgsz, batch=8, device=device, workers=0,
                               classes=VEHICLES, conf=0.001, plots=False, verbose=False,
                               project=str(KIT / "runs"), name=f"val_{tag}", exist_ok=True)
    return float(r.box.map50), float(r.box.map), float(r.box.mp), float(r.box.mr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model"); ap.add_argument("--model-sha256", help="checksum of a --model that is not a stock model")
    ap.add_argument("--imgsz", type=int); ap.add_argument("--epochs", type=int)
    ap.add_argument("--step", type=int, help="use every Nth video frame for training (1 = all)")
    ap.add_argument("--batch", type=int)
    ap.add_argument("--out", help="folder that keeps training progress (use a Google Drive folder so a disconnect loses nothing)")
    a = ap.parse_args()
    RUNS = Path(a.out) if a.out else KIT / "runs"
    RUNS.mkdir(parents=True, exist_ok=True)
    import torch
    from ultralytics import YOLO
    gpu = torch.cuda.is_available()
    device = 0 if gpu else "cpu"
    # GPU: best quality setup.  CPU: smaller and cheaper so that it finishes in a few hours.
    model_name = a.model or ("yolov8m.pt" if gpu else "yolov8s.pt")
    imgsz = a.imgsz or (960 if gpu else 640)
    epochs = a.epochs or (25 if gpu else 12)
    step = a.step or (2 if gpu else 4)
    batch = a.batch or (-1 if gpu else 8)
    log(f"device={'GPU ' + torch.cuda.get_device_name(0) if gpu else 'CPU'}  model={model_name}  imgsz={imgsz}  epochs={epochs}  step={step}")
    if not gpu:
        torch.set_num_threads(max(1, (os.cpu_count() or 4) - 2))

    log("Step 1/4: building the dataset from the simulation videos ...")
    n, val_j = build_dataset(step, 3)
    log(f"  train images {n['train']}, test images {n['val']} from held-out junctions {val_j}")

    log("Step 2/4: training ...")
    t0 = time.time()
    last = RUNS / "sim" / "weights" / "last.pt"
    resume = last.exists()
    if resume:
        log(f"  found saved progress {last} - continuing where it stopped")
        model = YOLO(str(last))
        model.train(resume=True)
    else:
        weights = trusted_weights(model_name, a.model_sha256)
        model = YOLO(weights)
    if not resume:
      model.train(data=str(KIT / "data.yaml"), epochs=epochs, imgsz=imgsz, batch=batch, device=device,
                workers=0 if os.name == "nt" else 4, patience=15, cos_lr=True, close_mosaic=max(2, epochs // 8),
                mosaic=1.0, scale=0.4, fliplr=0.5, degrees=0.0, hsv_s=0.5, hsv_v=0.35,
                freeze=None if gpu else 10, amp=gpu, plots=False, seed=0,
                project=str(RUNS), name="sim", exist_ok=True, verbose=True, save_period=1)
    best = RUNS / "sim" / "weights" / "best.pt"
    log(f"  training took {(time.time() - t0) / 60:.0f} min")

    log("Step 3/4: testing stock model and new model on the held-out junctions ...")
    stock = val_metrics(trusted_weights("yolov8m.pt"), imgsz, device, "stock")
    new = val_metrics(best, imgsz, device, "new")

    log("Step 4/4: writing result ...")
    out = KIT / "result"
    out.mkdir(exist_ok=True)
    shutil.copy(best, out / "urbanflow_sim_trained.pt")
    sha = hashlib.sha256((out / "urbanflow_sim_trained.pt").read_bytes()).hexdigest()
    (out / "run-backend-sim-trained.bat").write_text(
        "@echo off\r\nREM Starts the Urban Flow backend with the simulation-trained model.\r\n"
        "REM Put this file and urbanflow_sim_trained.pt and geometry_sim.json next to run-backend.bat.\r\n"
        'setlocal\r\ncd /d "%~dp0"\r\n'
        'set "YOLO_MODEL_PATH=%~dp0urbanflow_sim_trained.pt"\r\n'
        f'set "CUSTOM_TRUSTED_MODEL_SHA256={sha}"\r\n'
        'set "URBANFLOW_CAMERA_GEOMETRY=%~dp0geometry_sim.json"\r\n'
        "set URBANFLOW_ZONE_BORDER_MARGIN=0\r\n"
        'call "%~dp0run-backend.bat"\r\n')
    shutil.copy(KIT / "geometry_sim.json", out / "geometry_sim.json")
    rep = ["Urban Flow simulation-trained detector - report", "",
           f"setup: {model_name}, {imgsz}px, {epochs} epochs, device {'GPU' if gpu else 'CPU'}",
           f"test = whole junctions never seen in training: {val_j}", "",
           "Vehicles only (car, bike, bus, truck).  Higher is better.",
           f"  stock yolov8m : mAP50 {stock[0]:.3f}  mAP50-95 {stock[1]:.3f}  precision {stock[2]:.3f}  recall {stock[3]:.3f}",
           f"  new model     : mAP50 {new[0]:.3f}  mAP50-95 {new[1]:.3f}  precision {new[2]:.3f}  recall {new[3]:.3f}", "",
           "VERDICT: " + ("new model is better on simulation videos" if new[1] > stock[1] else "new model is NOT better - do not use it"),
           f"SHA256: {sha}"]
    (out / "report.txt").write_text("\n".join(rep))
    print("\n".join(rep))
    with zipfile.ZipFile(KIT / "result.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in out.iterdir():
            z.write(f, f.name)
    if a.out:
        shutil.copy(KIT / "result.zip", RUNS / "result.zip")
    log("DONE. Take result.zip (or the 'result' folder).")


if __name__ == "__main__":
    main()
