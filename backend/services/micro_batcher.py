# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Thread-safe cross-camera micro-batcher for GPU YOLO inference (v3 final safety fixes).
# Safety guarantees:
# 1. Model-epoch isolation: requests queued before notify_model_switch() are explicitly
#    cancelled with RuntimeError if not yet started, and _execute_group() re-checks the
#    epoch under _epoch_lock right before model.predict() so a stale request NEVER runs
#    silently on a replacement model.
# 2. Strict single-worker lifecycle: shutdown(timeout) keeps self._worker set if the
#    thread is still alive past timeout, and start() refuses to launch a second worker
#    while the original worker is still alive.
# 3. Full canonical grouping key across ALL behavioral predict_kwargs (including
#    agnostic_nms, augment, retina_masks, etc.) and model_epoch.
# 4. Bounded queue overflow tracking, timeout cancellation, and 1:1 camera routing.

from __future__ import annotations

import concurrent.futures
import logging
import queue
import threading
import time
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

try:
    import torch
except (ImportError, OSError):
    torch = None

LOGGER = logging.getLogger("urban_flow.micro_batcher")

_NON_BEHAVIORAL_KEYS = frozenset(
    {"verbose", "stream", "save", "save_txt", "save_conf", "save_crop", "show", "project", "name", "exist_ok"}
)


def _canonicalize_value(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return (type(val).__name__, val)
    if isinstance(val, (list, tuple)):
        return ("seq", tuple(_canonicalize_value(x) for x in val))
    if isinstance(val, (set, frozenset)):
        canon = sorted((_canonicalize_value(x) for x in val), key=lambda t: repr(t))
        return ("set", tuple(canon))
    if isinstance(val, dict):
        items = sorted(((str(k), _canonicalize_value(v)) for k, v in val.items()), key=lambda kv: kv[0])
        return ("dict", tuple(items))
    return ("repr", type(val).__name__, repr(val))


def build_group_key(predict_kwargs: dict[str, Any], model_epoch: int = 0) -> tuple:
    items = []
    for k, v in predict_kwargs.items():
        if k in _NON_BEHAVIORAL_KEYS or k == "batch":
            continue
        items.append((str(k), _canonicalize_value(v)))
    items.sort(key=lambda kv: kv[0])
    return ("epoch", int(model_epoch), tuple(items))


@dataclass
class _BatchRequest:
    camera_id: str
    frame_seq: int
    frame: np.ndarray
    enqueue_time: float
    future: concurrent.futures.Future
    predict_kwargs: dict[str, Any]
    model_epoch: int
    cancelled: bool = False


class CrossCameraMicroBatcher:
    """Bounded-queue micro-batcher executing up to 4 compatible frames per GPU forward pass."""

    def __init__(
        self,
        model_getter: Callable[[], Any],
        inference_lock: threading.RLock,
        *,
        max_batch_size: int = 4,
        max_delay_ms: float = 8.0,
        max_queue_size: int = 64,
    ):
        self._model_getter = model_getter
        self._inference_lock = inference_lock
        self.max_batch_size = max(1, min(4, int(max_batch_size)))
        self.max_delay_ms = max(0.0, min(100.0, float(max_delay_ms)))
        self.max_queue_size = max(1, min(512, int(max_queue_size)))
        self._queue: queue.Queue[_BatchRequest | None] = queue.Queue(maxsize=self.max_queue_size)
        self._worker: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._epoch_lock = threading.RLock()
        self._metrics_lock = threading.Lock()
        self._model_epoch = 0
        self._batches = 0
        self._frames = 0
        self._dropped = 0
        self._cancelled = 0
        self._stale_epoch_cancelled = 0
        self._max_q_depth = 0
        self._total_wait_ms = 0.0
        self._total_infer_ms = 0.0
        self._total_e2e_ms = 0.0

    def _cancel_stale_queued_requests(self, new_epoch: int) -> int:
        """Explicitly cancel any queued requests belonging to an older model epoch."""
        kept: list[_BatchRequest | None] = []
        cancelled = 0
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is None:
                kept.append(item)
            elif item.model_epoch < new_epoch:
                item.cancelled = True
                cancelled += 1
                if not item.future.done():
                    item.future.set_exception(
                        RuntimeError(
                            f"Model switched (epoch {item.model_epoch} -> {new_epoch}) before queued request executed."
                        )
                    )
            else:
                kept.append(item)
        for item in kept:
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                if item is not None and not item.future.done():
                    item.future.set_exception(RuntimeError("Queue full while re-queueing post-switch request."))
        return cancelled

    def notify_model_switch(self, on_switch: Callable[[], None] | None = None) -> int:
        """Atomically bump model epoch, execute optional model swap callback, and cancel
        all queued stale-epoch requests under _epoch_lock so NO stale request can ever run
        silently on the replacement model."""
        with self._epoch_lock:
            self._model_epoch += 1
            new_epoch = self._model_epoch
            if on_switch is not None:
                on_switch()
            stale = self._cancel_stale_queued_requests(new_epoch)
        if stale:
            with self._metrics_lock:
                self._stale_epoch_cancelled += stale
                self._cancelled += stale
        return new_epoch

    @property
    def model_epoch(self) -> int:
        with self._epoch_lock:
            return self._model_epoch

    def is_running(self) -> bool:
        with self._lock:
            return self._worker is not None and self._worker.is_alive() and not self._stop_event.is_set()

    def is_worker_alive(self) -> bool:
        with self._lock:
            return self._worker is not None and self._worker.is_alive()

    def start(self) -> None:
        with self._lock:
            if self._worker is not None:
                if self._worker.is_alive():
                    if self._stop_event.is_set():
                        raise RuntimeError(
                            "Previous micro-batcher worker is still alive after shutdown timeout; "
                            "refusing to start a duplicate worker."
                        )
                    return
                # Previous worker has genuinely terminated; safe to clear
                self._worker = None
            self._stop_event.clear()
            self._worker = threading.Thread(
                target=self._loop,
                name="urbanflow-micro-batcher",
                daemon=True,
            )
            self._worker.start()

    def shutdown(self, timeout: float = 3.0) -> bool:
        """Signal shutdown, join up to timeout, and fail queued futures.

        Returns True if the worker terminated cleanly, False if it is still alive
        (in which case self._worker is RETAINED so start() cannot spawn a duplicate).
        """
        self._stop_event.set()
        with self._lock:
            worker = self._worker
        if worker is not None:
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass
            worker.join(timeout=timeout)
            with self._lock:
                if not worker.is_alive():
                    self._worker = None
                    clean = True
                else:
                    LOGGER.warning("Micro-batcher worker still alive after %.2fs shutdown timeout.", timeout)
                    clean = False
        else:
            clean = True

        # Fail any leftover queued requests cleanly so callers never hang
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is not None:
                item.cancelled = True
                if not item.future.done():
                    item.future.set_exception(RuntimeError("Micro-batcher shut down before request executed."))
        return clean

    def submit(
        self,
        *,
        camera_id: str,
        frame_seq: int,
        frame: np.ndarray,
        predict_kwargs: dict[str, Any],
        timeout: float = 5.0,
    ) -> Any:
        self.start()
        fut: concurrent.futures.Future = concurrent.futures.Future()
        with self._epoch_lock:
            epoch = self._model_epoch
        req = _BatchRequest(
            camera_id=str(camera_id),
            frame_seq=int(frame_seq),
            frame=frame,
            enqueue_time=time.perf_counter(),
            future=fut,
            predict_kwargs=dict(predict_kwargs),
            model_epoch=epoch,
        )
        try:
            self._queue.put_nowait(req)
        except queue.Full:
            with self._metrics_lock:
                self._dropped += 1
            raise RuntimeError(
                f"Micro-batcher queue full ({self.max_queue_size}); frame dropped for camera={camera_id}"
            )
        qsize = self._queue.qsize()
        with self._metrics_lock:
            if qsize > self._max_q_depth:
                self._max_q_depth = qsize
        try:
            return fut.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            req.cancelled = True
            fut.cancel()
            with self._metrics_lock:
                self._cancelled += 1
            raise

    def submit_batch_async(
        self,
        items: list[tuple[str, int, np.ndarray]],
        predict_kwargs: dict[str, Any],
    ) -> list[concurrent.futures.Future]:
        self.start()
        futures: list[concurrent.futures.Future] = []
        now = time.perf_counter()
        with self._epoch_lock:
            epoch = self._model_epoch
        for camera_id, frame_seq, frame in items:
            fut: concurrent.futures.Future = concurrent.futures.Future()
            req = _BatchRequest(
                camera_id=str(camera_id),
                frame_seq=int(frame_seq),
                frame=frame,
                enqueue_time=now,
                future=fut,
                predict_kwargs=dict(predict_kwargs),
                model_epoch=epoch,
            )
            try:
                self._queue.put_nowait(req)
                futures.append(fut)
            except queue.Full:
                with self._metrics_lock:
                    self._dropped += 1
                fut.set_exception(
                    RuntimeError(
                        f"Micro-batcher queue full ({self.max_queue_size}); frame dropped for camera={camera_id}"
                    )
                )
                futures.append(fut)
        qsize = self._queue.qsize()
        with self._metrics_lock:
            if qsize > self._max_q_depth:
                self._max_q_depth = qsize
        return futures

    def get_metrics(self) -> dict[str, Any]:
        with self._metrics_lock:
            batches = self._batches
            frames = self._frames
            return {
                "max_batch_size": self.max_batch_size,
                "max_delay_ms": self.max_delay_ms,
                "max_queue_size": self.max_queue_size,
                "model_epoch": self.model_epoch,
                "worker_alive": self.is_worker_alive(),
                "current_queue_depth": self._queue.qsize(),
                "max_queue_depth": self._max_q_depth,
                "batches_executed": batches,
                "frames_processed": frames,
                "dropped_frames": self._dropped,
                "cancelled_frames": self._cancelled,
                "stale_epoch_cancelled": self._stale_epoch_cancelled,
                "avg_batch_size": round(frames / batches, 3) if batches else 0.0,
                "avg_wait_ms": round(self._total_wait_ms / frames, 3) if frames else 0.0,
                "avg_infer_ms": round(self._total_infer_ms / batches, 3) if batches else 0.0,
                "avg_e2e_ms": round(self._total_e2e_ms / frames, 3) if frames else 0.0,
            }

    def reset_metrics(self) -> None:
        with self._metrics_lock:
            self._batches = 0
            self._frames = 0
            self._dropped = 0
            self._cancelled = 0
            self._stale_epoch_cancelled = 0
            self._max_q_depth = 0
            self._total_wait_ms = 0.0
            self._total_infer_ms = 0.0
            self._total_e2e_ms = 0.0

    def _group_compatible(self, batch: list[_BatchRequest]) -> list[list[_BatchRequest]]:
        groups: dict[tuple, list[_BatchRequest]] = {}
        for req in batch:
            if req.cancelled or req.future.cancelled() or req.future.done():
                continue
            key = build_group_key(req.predict_kwargs, model_epoch=req.model_epoch)
            groups.setdefault(key, []).append(req)
        return list(groups.values())

    def _loop(self) -> None:
        while True:
            if self._stop_event.is_set() and self._queue.empty():
                break
            try:
                first = self._queue.get(timeout=0.05)
            except queue.Empty:
                continue
            if first is None:
                break
            if first.cancelled or first.future.cancelled() or first.future.done():
                continue

            batch: list[_BatchRequest] = [first]
            deadline = time.perf_counter() + (self.max_delay_ms / 1000.0)
            while len(batch) < self.max_batch_size:
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    try:
                        nxt = self._queue.get_nowait()
                    except queue.Empty:
                        break
                else:
                    try:
                        nxt = self._queue.get(timeout=remaining)
                    except queue.Empty:
                        break
                if nxt is None:
                    self._stop_event.set()
                    break
                if nxt.cancelled or nxt.future.cancelled() or nxt.future.done():
                    continue
                batch.append(nxt)

            for group in self._group_compatible(batch):
                self._execute_group(group)

    def _execute_group(self, group: list[_BatchRequest]) -> None:
        # Hold _epoch_lock across epoch verification + model lookup + predict so a
        # replacement model can NEVER silently serve a stale-epoch request.
        with self._epoch_lock:
            current_epoch = self._model_epoch
            active: list[_BatchRequest] = []
            for r in group:
                if r.cancelled or r.future.cancelled() or r.future.done():
                    continue
                if r.model_epoch != current_epoch:
                    r.cancelled = True
                    with self._metrics_lock:
                        self._stale_epoch_cancelled += 1
                        self._cancelled += 1
                    if not r.future.done():
                        r.future.set_exception(
                            RuntimeError(
                                f"Model switched (epoch {r.model_epoch} -> {current_epoch}) before request executed."
                            )
                        )
                    continue
                active.append(r)

            if not active:
                return

            start_infer = time.perf_counter()
            try:
                model = self._model_getter()
                frames = [r.frame for r in active]
                kw = dict(active[0].predict_kwargs)
                kw["batch"] = len(frames)
                ctx = torch.inference_mode() if torch is not None else nullcontext()
                with ctx, self._inference_lock:
                    results = model.predict(frames, **kw)
                end_infer = time.perf_counter()
            except Exception as exc:
                LOGGER.exception("Micro-batch execution failed: %s", exc)
                for req in active:
                    if not req.future.done() and not req.cancelled:
                        req.future.set_exception(exc)
                return

        if len(results) != len(active):
            err = RuntimeError(f"Batched predict returned {len(results)} results for {len(active)} frames")
            for req in active:
                if not req.future.done() and not req.cancelled:
                    req.future.set_exception(err)
            return

        infer_ms = (end_infer - start_infer) * 1000.0
        with self._metrics_lock:
            self._batches += 1
            self._frames += len(active)
            self._total_infer_ms += infer_ms
            for r in active:
                self._total_wait_ms += (start_infer - r.enqueue_time) * 1000.0
                self._total_e2e_ms += (end_infer - r.enqueue_time) * 1000.0
        for req, res in zip(active, results):
            if not req.future.done() and not req.cancelled:
                req.future.set_result(res)
