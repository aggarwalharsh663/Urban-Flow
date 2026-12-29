# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Train and evaluate yolov8s on incoming-facing VIT_Campus_Sim CCTV clips."""
import os
import shutil
import sys
import time
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "VIT_SimTraining"
CLIPS = sorted((KIT / "clips").glob("VIT-Cam-*.mp4"))
WORK = KIT / "dataset"
BACKEND = ROOT / "backend"
INSTALLED_BACKEND = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Urban Flow" / "backend"

VEHICLE_IDS = [2, 3, 5, 7]
COCO_80 = (
    "person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign "
    "parking_meter bench bird cat dog horse sheep cow elephant bear zebra giraffe backpack umbrella handbag "
    "tie suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove skateboard surfboard "
    "tennis_racket bottle wine_glass cup fork knife spoon bowl banana apple sandwich orange broccoli carrot "
    "hot_dog pizza donut cake chair couch potted_plant bed dining_table toilet tv laptop mouse remote "
    "keyboard cell_phone microwave oven toaster sink refrigerator book clock vase scissors teddy_bear "
    "hair_drier toothbrush"
).split()
COCO_80 = [c.replace("_", " ") for c in COCO_80]


def trusted_weights(name):
    """A stock model whose checksum is right. YOLO() would download a missing file and load it unchecked (FL-5)."""
    sys.path.insert(0, str(BACKEND))
    from security_config import verify_model_integrity
    if not verify_model_integrity(BACKEND / name):
        sys.exit(f"{BACKEND / name} is missing or is not the expected file.")
    return str(BACKEND / name)


def main():
    t_start = time.time()
    if WORK.exists():
        shutil.rmtree(WORK)
    for sp in ("train", "val"):
        (WORK / "images" / sp).mkdir(parents=True, exist_ok=True)
        (WORK / "labels" / sp).mkdir(parents=True, exist_ok=True)

    teacher = YOLO(trusted_weights("yolov8m.pt"))
    torch.set_num_threads(min(16, os.cpu_count() or 8))

    counts = {"train": 0, "val": 0}
    boxes_total = {"train": 0, "val": 0}

    # Hold out Cam-4 as unseen validation junction
    for idx, clip in enumerate(CLIPS):
        split = "val" if "Cam-4" in clip.name else "train"
        step = 3 if "Cam-1" in clip.name else 2
        cap = cv2.VideoCapture(str(clip))
        batch_imgs, batch_names = [], []
        fi = 0

        def flush():
            if not batch_imgs:
                return
            with torch.inference_mode():
                results = teacher.predict(
                    batch_imgs,
                    verbose=False,
                    classes=VEHICLE_IDS,
                    conf=0.22,
                    imgsz=960,
                    augment=False,
                    batch=len(batch_imgs),
                )
            for img, name, res in zip(batch_imgs, batch_names, results):
                h, w = img.shape[:2]
                lines = []
                if res.boxes is not None and len(res.boxes):
                    xyxy = res.boxes.xyxy.cpu().numpy()
                    clss = res.boxes.cls.cpu().numpy().astype(int)
                    for (x0, y0, x1, y1), cid in zip(xyxy, clss):
                        if cid not in VEHICLE_IDS:
                            continue
                        bw, bh = (x1 - x0) / w, (y1 - y0) / h
                        cx, cy = (x0 + x1) / 2 / w, (y0 + y1) / 2 / h
                        if bw * w < 8 or bh * h < 8:
                            continue
                        lines.append(f"{cid} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
                cv2.imwrite(str(WORK / "images" / split / f"{name}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
                (WORK / "labels" / split / f"{name}.txt").write_text("\n".join(lines), encoding="utf-8")
                counts[split] += 1
                boxes_total[split] += len(lines)
            batch_imgs.clear()
            batch_names.clear()

        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if fi % step == 0:
                batch_imgs.append(frame)
                batch_names.append(f"j{idx+1}_f{fi:04d}")
                if len(batch_imgs) >= 8:
                    flush()
            fi += 1
        flush()
        cap.release()
        print(f"Prepared {clip.name} -> split={split} frames_so_far={counts[split]}", flush=True)

    names_yaml = "\n".join(f"  {i}: {nm}" for i, nm in enumerate(COCO_80))
    data_yaml = KIT / "data.yaml"
    data_yaml.write_text(
        f"path: {WORK.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n{names_yaml}\n",
        encoding="utf-8",
    )
    print(f"Dataset ready: train={counts['train']} imgs ({boxes_total['train']} boxes), val={counts['val']} imgs ({boxes_total['val']} boxes)", flush=True)

    # Baseline val on stock yolov8s.pt
    stock = YOLO(trusted_weights("yolov8s.pt"))
    m_stock = stock.val(data=str(data_yaml), imgsz=640, batch=8, verbose=False, plots=False)
    print(f"STOCK_VAL mAP50={m_stock.box.map50:.4f} mAP50_95={m_stock.box.map:.4f} P={m_stock.box.mp:.4f} R={m_stock.box.mr:.4f}", flush=True)

    # Fine-tune yolov8s.pt on VIT_Campus_Sim
    student = YOLO(trusted_weights("yolov8s.pt"))
    student.train(
        data=str(data_yaml),
        epochs=8,
        patience=4,
        imgsz=640,
        batch=16,
        workers=4,
        lr0=0.002,
        cos_lr=True,
        project=str(KIT / "runs"),
        name="vit_sim_s",
        exist_ok=True,
        verbose=False,
        plots=False,
    )
    best_pt = KIT / "runs" / "vit_sim_s" / "weights" / "best.pt"
    trained = YOLO(str(best_pt))
    m_new = trained.val(data=str(data_yaml), imgsz=640, batch=8, verbose=False, plots=False)
    print(f"TRAINED_VAL mAP50={m_new.box.map50:.4f} mAP50_95={m_new.box.map:.4f} P={m_new.box.mp:.4f} R={m_new.box.mr:.4f}", flush=True)

    out_pt = BACKEND / "urbanflow_vit_sim.pt"
    shutil.copy2(best_pt, out_pt)
    if INSTALLED_BACKEND.is_dir():
        shutil.copy2(best_pt, INSTALLED_BACKEND / "urbanflow_vit_sim.pt")
    print(f"Saved {out_pt} in {time.time() - t_start:.1f}s", flush=True)


if __name__ == "__main__":
    main()
