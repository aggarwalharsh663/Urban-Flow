# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Keeps Windows from slowing the analysis down.

Windows 11 puts programs without a window into a power-saving mode, above all on battery: they get the slow processor
cores and a low clock speed. The engine has no window, so loading the model and analysing took several times as long.
This does not raise its priority: it gets no turn before other programs.
"""
from __future__ import annotations

import ctypes
import logging
import sys

LOGGER = logging.getLogger("urban_flow.cpu_speed")

_POWER_THROTTLING = 4  # ProcessPowerThrottling
_EXECUTION_SPEED = 1  # PROCESS_POWER_THROTTLING_EXECUTION_SPEED


class _PowerThrottling(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("control", ctypes.c_uint32), ("state", ctypes.c_uint32)]


def use_full_cpu_speed() -> bool:
    """Asks Windows not to run this program in power-saving mode. False when that is not possible: it still works, but slower."""
    if sys.platform != "win32":
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        wanted = _PowerThrottling(1, _EXECUTION_SPEED, 0)  # we decide about the speed, and it is not slowed down
        if kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), _POWER_THROTTLING, ctypes.byref(wanted), ctypes.sizeof(wanted)):
            return True
        LOGGER.warning("Windows may slow the analysis down (error %s).", ctypes.get_last_error())
    except (OSError, AttributeError) as exc:  # a Windows without this function
        LOGGER.warning("Windows may slow the analysis down: %s", exc)
    return False
