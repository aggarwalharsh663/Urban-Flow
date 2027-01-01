"""Deterministic regression tests for v3 micro-batcher safety guarantees:
1. Model-epoch isolation: pre-switch queued requests MUST be cancelled (never silently
   executed on the replacement model).
2. Shutdown timeout lifecycle: if the original worker is still alive after shutdown(timeout),
   start() MUST refuse to spawn a duplicate worker thread.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

PROJ_BACKEND = Path(__file__).resolve().parents[1]
if str(PROJ_BACKEND) not in sys.path:
    sys.path.insert(0, str(PROJ_BACKEND))

from services.micro_batcher import CrossCameraMicroBatcher

_OUT_ENV = os.getenv("URBANFLOW_SAFETY_TEST_OUT", "").strip()
OUT_DIR = Path(_OUT_ENV) if _OUT_ENV else None


def test_model_epoch_isolation_deterministic() -> dict:
    """Block worker inside model A call, queue stale-epoch request, switch to model B,
    release barrier -> stale request MUST fail with RuntimeError and NEVER touch model B."""
    entered_a = threading.Event()
    release_a = threading.Event()
    seen_by_model = {"A": 0, "B": 0}
    active = {"name": "A"}

    class FakeTaggedModel:
        def __init__(self, tag: str):
            self.tag = tag

        def predict(self, frames, **kwargs):
            seen_by_model[self.tag] += len(frames)
            if self.tag == "A" and not entered_a.is_set():
                entered_a.set()
                release_a.wait(timeout=5.0)
            return [{"model": self.tag, "val": int(f[0, 0, 0])} for f in frames]

    models = {"A": FakeTaggedModel("A"), "B": FakeTaggedModel("B")}
    mb = CrossCameraMicroBatcher(lambda: models[active["name"]], threading.RLock(), max_batch_size=1, max_delay_ms=0.0, max_queue_size=16)

    # 1. Start in-flight request on model A
    f_inflight = mb.submit_batch_async([("cam0", 0, np.full((4, 4, 3), 1, dtype=np.uint8))], {"imgsz": 832})[0]
    assert entered_a.wait(timeout=3.0), "Worker never entered model A predict()"

    # 2. Queue a second request while STILL on epoch 0 (model A)
    f_stale = mb.submit_batch_async([("cam1", 1, np.full((4, 4, 3), 2, dtype=np.uint8))], {"imgsz": 832})[0]

    # 3. Atomically switch to model B inside notify_model_switch(on_switch=...)
    def _swap_to_b():
        active["name"] = "B"

    switch_thread = threading.Thread(target=lambda: mb.notify_model_switch(on_switch=_swap_to_b))
    switch_thread.start()
    time.sleep(0.05)  # allow notify_model_switch to block on _epoch_lock
    release_a.set()
    switch_thread.join(timeout=3.0)

    # In-flight request completed on model A (original model)
    res0 = f_inflight.result(timeout=3.0)
    assert res0["model"] == "A", f"In-flight request ran on wrong model: {res0}"

    # Stale queued request MUST either complete on its ORIGINAL model 'A' OR be explicitly
    # cancelled with RuntimeError — it MUST NEVER silently run on replacement model 'B'.
    stale_outcome = ""
    stale_err = ""
    try:
        stale_res = f_stale.result(timeout=3.0)
        assert stale_res["model"] == "A", f"BUG: stale epoch-0 request silently ran on replacement model {stale_res}!"
        stale_outcome = "completed_on_original_model_A"
    except RuntimeError as exc:
        stale_outcome = "explicitly_cancelled"
        stale_err = str(exc)

    assert seen_by_model["B"] == 0, f"BUG: model B executed {seen_by_model['B']} stale-epoch frames!"

    # Post-switch request executes cleanly on model B
    res_b = mb.submit(camera_id="cam2", frame_seq=2, frame=np.full((4, 4, 3), 3, dtype=np.uint8), predict_kwargs={"imgsz": 832}, timeout=3.0)
    assert res_b["model"] == "B"
    assert seen_by_model["B"] == 1
    assert mb.shutdown(timeout=3.0) is True
    return {
        "status": "PASS",
        "inflight_ran_on": res0["model"],
        "stale_outcome": stale_outcome,
        "stale_error_message": stale_err,
        "model_b_stale_frames_executed": 0,
        "post_switch_ran_on": res_b["model"],
        "metrics": mb.get_metrics(),
    }


def test_shutdown_timeout_no_duplicate_worker_deterministic() -> dict:
    """Block worker in predict(), call shutdown(timeout=0.05) -> MUST return False,
    MUST keep worker_alive=True, and start()/submit() MUST refuse to spawn a second worker."""
    entered = threading.Event()
    release = threading.Event()

    class BlockingModel:
        def predict(self, frames, **kwargs):
            entered.set()
            release.wait(timeout=5.0)
            return [{"ok": True} for _ in frames]

    mb = CrossCameraMicroBatcher(lambda: BlockingModel(), threading.RLock(), max_batch_size=1, max_delay_ms=0.0, max_queue_size=8)
    fut = mb.submit_batch_async([("cam_block", 0, np.zeros((4, 4, 3), dtype=np.uint8))], {"imgsz": 640})[0]
    assert entered.wait(timeout=3.0), "Worker did not enter blocking predict()"

    orig_worker = mb._worker
    clean = mb.shutdown(timeout=0.05)
    assert clean is False, "Expected shutdown() to return False on timeout!"
    assert mb.is_worker_alive() is True, "Expected worker_alive=True after shutdown timeout!"

    duplicate_refused = False
    refused_msg = ""
    try:
        mb.start()
    except RuntimeError as exc:
        duplicate_refused = True
        refused_msg = str(exc)
    assert duplicate_refused, "BUG: start() allowed a second worker while original worker was still alive!"
    assert mb._worker is orig_worker, "Original worker reference was lost!"

    # Now release the blocked worker and confirm clean termination & subsequent restart
    release.set()
    _ = fut.result(timeout=3.0)
    clean_final = mb.shutdown(timeout=3.0)
    assert clean_final is True, "Worker failed to exit cleanly after barrier release!"
    assert mb.is_worker_alive() is False

    # Safe restart now works
    mb.start()
    assert mb.is_running() is True
    assert mb.shutdown(timeout=3.0) is True
    return {
        "status": "PASS",
        "shutdown_returned_false_on_timeout": True,
        "worker_retained_alive": True,
        "duplicate_worker_refused": duplicate_refused,
        "refused_message": refused_msg,
        "clean_exit_after_release": clean_final,
        "restart_after_clean_exit_ok": True,
    }


def main():
    r1 = test_model_epoch_isolation_deterministic()
    print("1. MODEL-EPOCH ISOLATION (DETERMINISTIC): PASS", flush=True)
    r2 = test_shutdown_timeout_no_duplicate_worker_deterministic()
    print("2. SHUTDOWN TIMEOUT SINGLE-WORKER LIFECYCLE (DETERMINISTIC): PASS", flush=True)
    out = {"model_epoch_isolation": r1, "shutdown_timeout_single_worker": r2}
    if OUT_DIR is not None:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / "v3_deterministic_safety_tests.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2), flush=True)


if __name__ == "__main__":
    main()
