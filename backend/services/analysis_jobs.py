# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Bounded execution of picture and video analysis for the HTTP API (UF-03).

Before its body is received, an upload needs a place from `JOBS.admit()` (UF-11). There are as many places as jobs
that can run or wait. Every analysis endpoint then runs inside `async with JOBS.job(request, kind) as job`. A job
- takes one of a fixed number of slots, or waits a short time in a bounded queue, or is refused with HTTP 429,
- is refused with HTTP 409 if the same files are already being analysed with the same settings,
- runs its work in a worker thread, so the server keeps answering other requests,
- is stopped on timeout, when the client disconnects, and at server shutdown,
- owns its files: they stay only if the whole request succeeds.

Python cannot kill a thread. A stopped job therefore keeps its slot and its files until its thread has really
ended. Only this makes the limit true, and only this lets Windows delete a video that was still open.

A thread that has not ended GIVE_UP_SECONDS after its job was stopped hangs inside a library (UF-13). Its job is given
up: the slot is free again and the detection model is loaded anew if the thread was using it. At most `max_jobs` given up
jobs are allowed, so there are never more than twice `max_jobs` of them. After that the next hanging job keeps its slot,
and if all are blocked, requests are told to restart Urban Flow. No thread can keep a stopped server running.

Settings (environment or backend/.env), all optional. The desktop app uses them too:
  URBANFLOW_MAX_CONCURRENT_JOBS          2    jobs at the same time (1-16). Detection itself is always one at a
                                              time, so a higher value mainly costs memory.
  URBANFLOW_MAX_QUEUED_JOBS              4    requests that may wait for a slot (0-100)
  URBANFLOW_QUEUE_WAIT_SECONDS          10    longest wait for a slot (0-300)
  URBANFLOW_IMAGE_TIMEOUT_SECONDS       45    one picture
  URBANFLOW_VIDEO_TIMEOUT_SECONDS      300    one video
  URBANFLOW_MULTI_VIDEO_TIMEOUT_SECONDS 580   up to four videos. The web page itself gives up after 600 s.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import shutil
import tempfile
import threading
import time
from collections import deque
from concurrent.futures import Future
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from starlette.exceptions import HTTPException as StarletteHTTPException

try:
    from security_config import (
        GLOBAL_INFERENCE_MANAGER,
        GLOBAL_STORAGE_MANAGER,
        INFERENCE_TIMEOUT_SECONDS_IMAGE,
        INFERENCE_TIMEOUT_SECONDS_MULTI_VIDEO,
        INFERENCE_TIMEOUT_SECONDS_VIDEO,
        MAX_CONCURRENT_INFERENCES,
        InvalidMediaError,
        OperationCancelledError,
    )
    from request_limits import disk_full_error, is_disk_full
    from services.detection import ModelUnavailableError, recover_model
    from services.error_log import new_error_id
    from services.worker_threads import start_worker
except ImportError:
    from backend.security_config import (
        GLOBAL_INFERENCE_MANAGER,
        GLOBAL_STORAGE_MANAGER,
        INFERENCE_TIMEOUT_SECONDS_IMAGE,
        INFERENCE_TIMEOUT_SECONDS_MULTI_VIDEO,
        INFERENCE_TIMEOUT_SECONDS_VIDEO,
        MAX_CONCURRENT_INFERENCES,
        InvalidMediaError,
        OperationCancelledError,
    )
    from backend.request_limits import disk_full_error, is_disk_full
    from backend.services.detection import ModelUnavailableError, recover_model
    from backend.services.error_log import new_error_id
    from backend.services.worker_threads import start_worker

LOGGER = logging.getLogger("urban_flow.jobs")
_POLL_SECONDS = 0.05
GIVE_UP_SECONDS = 60  # far more than the longest step that cannot be interrupted, one batch of the model
MIN_FREE_DISK_BYTES = 200 * 1024 * 1024  # uploads must never use the last space of the computer


class AnalysisError(Exception):
    """An error whose text is written for the user. Only this text reaches the HTTP response."""

    def __init__(self, status_code: int, code: str, message: str, *, error_id: str | None = None, retry_after: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.error_id = error_id
        self.headers = {"Retry-After": str(retry_after)} if retry_after else {}

    def body(self) -> dict:
        body = {"ok": False, "error": self.message, "detail": self.message, "code": self.code}
        if self.error_id:
            body["error_id"] = self.error_id
        return body


class WorkerCrashedError(RuntimeError):
    """The work ended with something that is not an ordinary exception, for example SystemExit."""


def _number(name: str, default: float, low: float, high: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not low <= value <= high:
        LOGGER.warning("%s must be a number from %g to %g. Using %g.", name, low, high, default)
        return default
    return value


@dataclass(frozen=True)
class JobLimits:
    max_jobs: int = MAX_CONCURRENT_INFERENCES
    max_queued: int = 4
    queue_wait: float = 10.0
    image_timeout: float = INFERENCE_TIMEOUT_SECONDS_IMAGE
    video_timeout: float = INFERENCE_TIMEOUT_SECONDS_VIDEO
    multi_video_timeout: float = INFERENCE_TIMEOUT_SECONDS_MULTI_VIDEO

    @classmethod
    def from_env(cls) -> "JobLimits":
        return cls(
            max_jobs=int(_number("URBANFLOW_MAX_CONCURRENT_JOBS", cls.max_jobs, 1, 16)),
            max_queued=int(_number("URBANFLOW_MAX_QUEUED_JOBS", cls.max_queued, 0, 100)),
            queue_wait=_number("URBANFLOW_QUEUE_WAIT_SECONDS", cls.queue_wait, 0, 300),
            image_timeout=_number("URBANFLOW_IMAGE_TIMEOUT_SECONDS", cls.image_timeout, 1, 3600),
            video_timeout=_number("URBANFLOW_VIDEO_TIMEOUT_SECONDS", cls.video_timeout, 1, 3600),
            multi_video_timeout=_number("URBANFLOW_MULTI_VIDEO_TIMEOUT_SECONDS", cls.multi_video_timeout, 1, 3600),
        )

    def timeout_for(self, kind: str) -> float:
        return {"image": self.image_timeout, "video": self.video_timeout, "multi_video": self.multi_video_timeout}[kind]


class AnalysisJob:
    def __init__(self, runner: "AnalysisJobRunner", kind: str, timeout: float, gone: asyncio.Task):
        self.id = new_error_id()
        self.kind = kind
        self.timeout = timeout
        self.deadline = time.monotonic() + timeout
        self._runner = runner
        self._gone = gone
        self._cancel = threading.Event()
        self._loop = asyncio.get_running_loop()
        self._cancelled = self._loop.create_future()  # the same for the waiting request
        self._lock = threading.Lock()
        self._threads = 0
        self._closed = False
        self._keep = False
        self._finished = False
        self._files: list[Path] = []
        self._work: str | None = None

    # -- files -----------------------------------------------------------------------------------------------
    def own(self, path: Path) -> Path:
        """Register an upload. The storage cleanup leaves it alone while the job runs."""
        GLOBAL_STORAGE_MANAGER.mark_active(path)
        self._files.append(path)
        return path

    def claim(self, work: str) -> None:
        """Name the work: the content of the files and the settings that matter. The same work never runs twice at once."""
        self._work = self._runner.claim(work)

    # -- cancellation ----------------------------------------------------------------------------------------
    def cancel(self) -> None:
        """Can be called from every thread while the server runs."""
        self._cancel.set()
        self._loop.call_soon_threadsafe(lambda: self._cancelled.done() or self._cancelled.set_result(None))

    def cancelled(self) -> bool:
        """The `cancellation_check` of the detection and tracking code."""
        return self._cancel.is_set() or time.monotonic() > self.deadline

    # -- work ------------------------------------------------------------------------------------------------
    def _call(self, fn: Callable, args: tuple, kwargs: dict) -> Any:
        if self.cancelled():
            raise OperationCancelledError("The job was stopped before its work began.")
        try:
            return fn(*args, **kwargs)
        except StopIteration as exc:  # asyncio cannot carry it
            raise WorkerCrashedError("StopIteration in the worker") from exc
        except Exception:
            raise
        except BaseException as exc:  # SystemExit in a worker must not stop the server
            raise WorkerCrashedError(f"{type(exc).__name__} in the worker") from exc

    def _thread_ended(self, future: Future) -> None:
        if not future.cancelled():
            future.exception()  # read it, the request handles it or has already gone
        with self._lock:
            self._threads -= 1
        self._finish_if_idle()

    async def run(self, fn: Callable, *args, **kwargs) -> Any:
        """Run fn in the worker thread of this job until it ends, the time is over, or the client has gone."""
        with self._lock:
            self._threads += 1
        try:
            future = self._runner.submit(self._call, fn, args, kwargs)
        except RuntimeError as exc:  # no new thread could be started
            with self._lock:
                self._threads -= 1
            LOGGER.error("Job %s: no worker thread available: %s", self.id, exc)
            raise AnalysisError(
                503, "worker_unavailable", "The analysis worker is not available. Please try again in a moment.",
                error_id=self.id, retry_after=10,
            ) from exc
        future.add_done_callback(self._thread_ended)
        waiter = asyncio.wrap_future(future)
        await asyncio.wait(
            {waiter, self._gone, self._cancelled}, timeout=max(0.0, self.deadline - time.monotonic()), return_when=asyncio.FIRST_COMPLETED
        )
        if waiter.done():
            return waiter.result()
        self.cancel()
        waiter.add_done_callback(lambda w: w.cancelled() or w.exception())
        raise OperationCancelledError("The job was stopped.")

    def stop_reason(self) -> AnalysisError:
        if self._gone.done():
            return AnalysisError(499, "client_disconnected", "The request was cancelled.", error_id=self.id)
        if time.monotonic() >= self.deadline:
            return AnalysisError(
                504, "analysis_timeout",
                f"The analysis timed out after {self.timeout:g} seconds. Try a shorter video.", error_id=self.id,
            )
        return AnalysisError(503, "analysis_cancelled", "The analysis was stopped. Please try again.", error_id=self.id)

    # -- end -------------------------------------------------------------------------------------------------
    def close(self, keep_files: bool) -> None:
        self._keep = keep_files
        self._gone.cancel()
        self._cancel.set()
        with self._lock:
            self._closed = True
        self._finish_if_idle()
        if not self._finished:
            asyncio.get_running_loop().call_later(GIVE_UP_SECONDS, self._give_up)

    def _give_up(self) -> None:
        if not self._finished and self._runner.job_lost(self, self._work):
            LOGGER.error("Job %s (%s) hangs %g seconds after it was stopped. It is given up.", self.id, self.kind, GIVE_UP_SECONDS)
            start_worker(recover_model, GIVE_UP_SECONDS / 2, name="ModelRecovery").add_done_callback(_log_failure)

    def _finish_if_idle(self) -> None:
        """Clean up once, after the request has ended and no thread of the job is left."""
        with self._lock:
            if self._finished or not self._closed or self._threads:
                return
            self._finished = True
        try:
            for path in self._files:
                GLOBAL_STORAGE_MANAGER.unmark_active(path)  # first, because it closes the file
                if not self._keep:
                    _delete_upload(path)
        except Exception:
            LOGGER.exception("Job %s: cleaning up the files failed", self.id)
        finally:
            self._runner.job_ended(self, self._work)


def _log_failure(future: Future) -> None:
    if future.exception():
        LOGGER.error("The detection model could not be loaded again", exc_info=future.exception())


def _delete_upload(path: Path) -> None:
    """Delete an upload, its temporary copy and the pictures made from it. Upload names are random, so the
    name part cannot match a file of another job."""
    for item in {path, *path.parent.glob(f"{path.stem}*"), *path.parent.glob(f".tmp_{path.stem}*")}:
        for attempt in range(5):
            try:
                item.unlink(missing_ok=True)
                break
            except OSError as exc:  # a virus scanner can hold a new file for a moment
                if attempt == 4:
                    LOGGER.warning("Could not delete %s, the daily cleanup will: %s", item, exc)
                else:
                    time.sleep(0.05)


class AnalysisJobRunner:
    def __init__(self, limits: JobLimits | None = None, slots=GLOBAL_INFERENCE_MANAGER):
        self.limits = limits or JobLimits.from_env()
        self._slots = slots
        self._slots.resize(self.limits.max_jobs)
        self._lock = threading.Lock()
        self._active: dict[str, AnalysisJob] = {}
        self._waiting: deque[object] = deque()
        self._admitted: dict[object, int] = {}  # bytes that an admitted upload may still write
        self._work: set[str] = set()
        self._lost: set[str] = set()  # given up jobs whose thread still hangs
        self._stopping = False

    def submit(self, fn: Callable, *args) -> Future:
        """One thread for one job, and a job needs a slot: this limits the number of threads."""
        return start_worker(fn, *args, name="AnalysisJob")

    @contextmanager
    def admit(self, size: int):
        """A place for one upload, until its request has ended. `size` is the most that it can write."""
        ticket = object()
        needed = 2 * size  # the received form, and the checked copy in the upload folder
        free = shutil.disk_usage(tempfile.gettempdir()).free
        with self._lock:
            full = len(self._admitted) >= self.limits.max_jobs + self.limits.max_queued
            enough = free - sum(self._admitted.values()) - needed >= MIN_FREE_DISK_BYTES
            if not full and enough:
                self._admitted[ticket] = needed
        if full:
            raise self._busy()
        if not enough:
            LOGGER.error("Upload refused: only %d MB free on the disk", free // (1024 * 1024))
            raise AnalysisError(
                507, "disk_full", "There is not enough free disk space for this upload. Free some space and try again."
            )
        try:
            yield
        finally:
            with self._lock:
                del self._admitted[ticket]

    def claim(self, work: str) -> str:
        with self._lock:
            if work in self._work:
                raise AnalysisError(
                    409, "duplicate_analysis",
                    "The same files are already being analysed. Please wait for that result.", retry_after=10,
                )
            self._work.add(work)
        return work

    def job_ended(self, job: AnalysisJob, work: str | None = None) -> None:
        with self._lock:
            known = self._active.pop(job.id, None)
            if known:  # the work of a lost job may already belong to a new one
                self._work.discard(work)
            self._lost.discard(job.id)
        if known:
            self._slots.release()

    def job_lost(self, job: AnalysisJob, work: str | None) -> bool:
        """Free the slot of a job whose thread hangs. Its files stay protected until the thread ends."""
        with self._lock:
            if len(self._lost) >= self.limits.max_jobs or self._active.pop(job.id, None) is None:
                return False
            self._work.discard(work)
            self._lost.add(job.id)
        self._slots.release()
        return True

    def open(self) -> None:
        """The server has ended, another one may start."""
        self._stopping = False

    def cancel_all(self) -> None:
        """Server shutdown: ask every job to stop, and start no new one."""
        self._stopping = True
        with self._lock:
            jobs = list(self._active.values())
        for job in jobs:
            job.cancel()

    async def wait_until_idle(self, seconds: float) -> bool:
        """Give stopped jobs the time to delete their files."""
        give_up = time.monotonic() + seconds
        while self._active and time.monotonic() < give_up:
            await asyncio.sleep(_POLL_SECONDS)
        if self._active:
            LOGGER.error("The server ends while %d analysis threads still run", len(self._active))
        return not self._active

    def status(self) -> dict:
        now = time.monotonic()
        with self._lock:
            jobs = list(self._active.values())
            return {
                "active": len(jobs),
                "waiting": len(self._waiting),
                "uploads": len(self._admitted),
                "max_active": self.limits.max_jobs,
                "max_waiting": self.limits.max_queued,
                # A job far over its time hangs inside a library and blocks its slot until a restart
                "overdue": sum(now > job.deadline + GIVE_UP_SECONDS for job in jobs),
                "given_up": len(self._lost),
            }

    def _busy(self) -> AnalysisError:
        status = self.status()
        LOGGER.warning("Analysis refused, all workers are busy: %s", status)
        if status["overdue"] >= self.limits.max_jobs:
            return AnalysisError(503, "analysis_stuck", "The analysis hangs. Please restart Urban Flow.")
        return AnalysisError(
            429, "capacity_exhausted",
            "Inference capacity exhausted: other videos are being analysed. Please retry in a few moments.",
            retry_after=10,
        )

    def _check_open(self) -> None:
        if self._stopping:
            raise AnalysisError(503, "shutting_down", "Urban Flow is being closed.")

    async def _wait_for_slot(self, gone: asyncio.Task) -> None:
        ticket = object()
        self._check_open()
        with self._lock:
            if not self._waiting and self._slots.acquire(timeout=0):
                return
            if len(self._waiting) >= self.limits.max_queued:
                ticket = None
            else:
                self._waiting.append(ticket)
        if ticket is None:
            raise self._busy()
        give_up = time.monotonic() + self.limits.queue_wait
        try:
            while True:
                with self._lock:
                    if self._waiting[0] is ticket and self._slots.acquire(timeout=0):
                        return
                if gone.done():
                    raise AnalysisError(499, "client_disconnected", "The request was cancelled.")
                self._check_open()
                if time.monotonic() >= give_up:
                    break
                await asyncio.sleep(_POLL_SECONDS)
        finally:
            with self._lock:
                self._waiting.remove(ticket)
        raise self._busy()

    @asynccontextmanager
    async def job(self, request, kind: str):
        gone = asyncio.ensure_future(_client_gone(request))
        try:
            await self._wait_for_slot(gone)
        except BaseException:
            gone.cancel()
            raise
        job = AnalysisJob(self, kind, self.limits.timeout_for(kind), gone)
        with self._lock:
            self._active[job.id] = job
        succeeded = False
        try:
            yield job
            succeeded = True
        except (AnalysisError, StarletteHTTPException):
            raise  # already written for the user
        except InvalidMediaError as exc:
            raise AnalysisError(400, "invalid_media", str(exc)) from exc
        except OperationCancelledError as exc:
            reason = job.stop_reason()
            LOGGER.warning("Job %s (%s) stopped: %s", job.id, kind, reason.code)
            raise reason from exc
        except ModelUnavailableError as exc:
            LOGGER.error("Job %s (%s): model unavailable", job.id, kind, exc_info=True)
            raise AnalysisError(
                503, "model_unavailable", "Local YOLO model is unavailable. Check model files.", error_id=job.id
            ) from exc
        except Exception as exc:
            LOGGER.exception("Job %s (%s) failed", job.id, kind)
            if is_disk_full(exc):
                raise disk_full_error() from exc
            raise AnalysisError(
                500, "analysis_failed",
                "Analysis failed due to an internal error. Please check server logs.", error_id=job.id,
            ) from exc
        finally:
            job.close(keep_files=succeeded)


async def _client_gone(request) -> None:
    """Return when the client has closed the connection."""
    try:
        while (await request.receive())["type"] != "http.disconnect":
            await asyncio.sleep(_POLL_SECONDS)
        return
    except Exception as exc:
        LOGGER.debug("Cannot watch the connection: %s", exc)
    await asyncio.Event().wait()
