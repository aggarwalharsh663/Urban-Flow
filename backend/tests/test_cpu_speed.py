# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Windows must not put the engine into its power-saving mode, and it gets no higher priority for that."""
import ctypes
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from services import cpu_speed

NORMAL = 0x20

ASK = """
import ctypes, sys
sys.path.insert(0, sys.argv[1])
k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = ctypes.c_void_p
def state():
    s = (ctypes.c_uint32 * 3)(1, 0, 0)
    assert k.GetProcessInformation(ctypes.c_void_p(k.GetCurrentProcess()), 4, s, 12)
    return s[1], s[2]
before = state()
exec(sys.argv[2])
print(before, state(), k.GetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess())))
"""


def ask(code):
    done = subprocess.run([sys.executable, "-c", ASK, str(BACKEND), code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip().splitlines()[-1]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_full_speed_without_a_higher_priority():
    answer = ask("from services.cpu_speed import use_full_cpu_speed; assert use_full_cpu_speed()")
    assert answer == f"(0, 0) (1, 0) {NORMAL}"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.parametrize("program", ["ipc_worker", "main"])
def test_both_engines_ask_for_it(program):
    assert ask(f"import {program}").startswith("(0, 0) (1, 0) ")


def test_a_refusal_is_reported_and_does_not_stop_the_start(monkeypatch, caplog):
    def missing(*args, **kwargs):
        raise OSError("not here")
    monkeypatch.setattr(cpu_speed.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", missing, raising=False)
    assert cpu_speed.use_full_cpu_speed() is False
    assert "slow the analysis down" in caplog.text


def test_other_systems_need_nothing(monkeypatch):
    monkeypatch.setattr(cpu_speed.sys, "platform", "linux")
    assert cpu_speed.use_full_cpu_speed() is False
