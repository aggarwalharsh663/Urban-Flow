"""Fine-tune yolov8s.pt on the exact 3D-to-2D VIT_Campus_Sim_Copy dataset."""
import os
import shutil
import sys
import time
from pathlib import Path

import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "VIT_SimTraining_Exact"
DATA_YAML = KIT / "data.yaml"
BACKEND = ROOT / "backend"
INSTALLED_BACKEND = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Urban Flow" / "backend"


def trusted_weights(name):
    """A stock model whose checksum is right. YOLO() would download a missing file and load it unchecked (FL-5)."""
    sys.path.insert(0, str(BACKEND))
    from security_config import verify_model_integrity
    if not verify_model_integrity(BACKEND / name):
        sys.exit(f"{BACKEND / name} is missing or is not the expected file.")
    return str(BACKEND / name)


def main():
    t0 = time.time()
    use_cuda = torch.cuda.is_available()
    device = 0 if use_cuda else "cpu"
    if not use_cuda:
        torch.set_num_threads(min(16, os.cpu_count() or 8))
    print(f"Training device={device} cuda={use_cuda} torch={torch.__version__}", flush=True)

    stock = YOLO(trusted_weights("yolov8s.pt"))
    m0 = stock.val(data=str(DATA_YAML), imgsz=640, batch=16 if use_cuda else 8, device=device, verbose=False, plots=False)
    print(f"STOCK_EXACT_VAL mAP50={m0.box.map50:.4f} mAP50_95={m0.box.map:.4f} P={m0.box.mp:.4f} R={m0.box.mr:.4f}", flush=True)

    model = YOLO(trusted_weights("yolov8s.pt"))
    model.train(
        data=str(DATA_YAML),
        epochs=20 if use_cuda else 10,
        patience=6,
        imgsz=640,
        batch=16,
        workers=4 if use_cuda else 2,
        device=device,
        lr0=0.002,
        cos_lr=True,
        project=str(KIT / "runs"),
        name="vit_exact_s",
        exist_ok=True,
        verbose=False,
        plots=False,
    )

    best_pt = KIT / "runs" / "vit_exact_s" / "weights" / "best.pt"
    trained = YOLO(str(best_pt))
    m1 = trained.val(data=str(DATA_YAML), imgsz=640, batch=16 if use_cuda else 8, device=device, verbose=False, plots=False)
    print(f"TRAINED_EXACT_VAL mAP50={m1.box.map50:.4f} mAP50_95={m1.box.map:.4f} P={m1.box.mp:.4f} R={m1.box.mr:.4f}", flush=True)

    out_pt = BACKEND / "urbanflow_vit_sim.pt"
    shutil.copy2(best_pt, out_pt)
    if INSTALLED_BACKEND.is_dir():
        shutil.copy2(best_pt, INSTALLED_BACKEND / "urbanflow_vit_sim.pt")
    print(f"Saved {out_pt} in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
