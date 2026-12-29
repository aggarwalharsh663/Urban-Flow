# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Worker threads that cannot keep the program alive (UF-13).

The threads of `concurrent.futures.ThreadPoolExecutor` are joined when Python ends, so one call that hangs inside a
video library would keep a stopped server running for ever. These threads are daemon threads. The caller limits how
many there are: one for each analysis place, and `Workers` for the videos of one job.
"""
from __future__ import annotations

import threading
from concurrent.futures import Future
from typing import Callable


def start_worker(fn: Callable, *args, name: str, gate: threading.Semaphore | None = None, **kwargs) -> Future:
    """Run fn in a new daemon thread. Raises RuntimeError if the system has no thread left."""
    future: Future = Future()

    def work() -> None:
        with gate or threading.Lock():
            if not future.set_running_or_notify_cancel():
                return
            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:  # the owner of the future gets it, like in ThreadPoolExecutor
                future.set_exception(exc)
            else:
                future.set_result(result)

    threading.Thread(target=work, name=name, daemon=True).start()
    return future


class Workers:
    """A few tasks, of which at most `max_running` run at the same time."""

    def __init__(self, max_running: int, name: str):
        self._gate, self._name = threading.Semaphore(max_running), name

    def submit(self, fn: Callable, *args, **kwargs) -> Future:
        return start_worker(fn, *args, name=self._name, gate=self._gate, **kwargs)
