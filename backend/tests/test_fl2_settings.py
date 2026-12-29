# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""FL-2: a malformed or senseless setting never keeps the backend from starting."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from services import video_tracker as vt  # noqa: E402

# setting: variable, default, lowest and highest value
TUNING = {
    "URBANFLOW_ZONE_BORDER_MARGIN": ("_DEEP_MARGIN", 0.035, 0, 0.5),
    "URBANFLOW_TRACK_SIZE_RATIO": ("_RATIO0", 2.5, 1, 10),
    "URBANFLOW_TRACK_JUMP_LENGTHS": ("_DISTK", 6.0, 0.1, 100),
    "URBANFLOW_MIN_ZONE_HITS": ("_MIN_ZONE_HITS", 2, 1, 100),
    "URBANFLOW_ONE_SIGHTING_CONF": ("_ONE_SIGHTING_CONF", 0.5, 0, 1),
    "URBANFLOW_DETECT_CONF": ("_DETECT_CONF", 0.25, 0.01, 1),
    "URBANFLOW_MIN_BOX_PX": ("_MIN_BOX_BASE", 12.0, 0, 1000),
    "URBANFLOW_MIN_BOX_FLOOR": ("_MIN_BOX_FLOOR", 6, 0, 1000),
    "URBANFLOW_MIN_SAMPLE_FPS": ("_MIN_SAMPLE_FPS", 0.0, 0, 1000),
    "URBANFLOW_EDGE_ASPECT": ("_EDGE_ASPECT", 4.5, 1, 100),
    "URBANFLOW_VIDEO_IMGSZ": ("VIDEO_INFERENCE_IMGSZ", 640, 320, 1280),
    "URBANFLOW_JUNCTION_SAMPLE_FPS": ("JUNCTION_VIDEO_SAMPLE_FPS", 3.0, 0.5, 10),
    "URBANFLOW_JUNCTION_MAX_FRAMES": ("JUNCTION_VIDEO_MAX_FRAMES", 48, 4, 180),
}


def start(module, tmp_path, show="{}", **settings):
    env = {k: v for k, v in os.environ.items() if k not in TUNING}
    env.update(URBAN_FLOW_DATA_DIR=str(tmp_path), **settings)
    code = f"import json, sys; sys.path.insert(0, '.'); import {module} as m; print(json.dumps({show}))"
    return subprocess.run([sys.executable, "-B", "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)


def tuning(tmp_path, **settings):
    show = "{%s}" % ", ".join(f"'{name}': m.{var}" for name, (var, *_) in TUNING.items())
    result = start("services.video_tracker", tmp_path, show, **settings)
    assert result.returncode == 0, result.stderr[-800:]
    return json.loads(result.stdout.splitlines()[-1]), result.stderr


@pytest.mark.parametrize("bad", ["abc", "nan", "inf", "-1", "1e999", "0x10", "1,5"])
def test_every_tuning_setting_survives_a_bad_value(bad, tmp_path):
    values, log = tuning(tmp_path, **dict.fromkeys(TUNING, bad))
    assert values == {name: spec[1] for name, spec in TUNING.items()}
    for name in TUNING:
        assert f"Setting {name} is not a number from" in log, "the user must be told"


def test_empty_means_default_and_is_no_mistake(tmp_path):
    values, log = tuning(tmp_path, **dict.fromkeys(TUNING, "  "))
    assert values == {name: spec[1] for name, spec in TUNING.items()} and "is not a number from" not in log


@pytest.mark.parametrize("end", [2, 3])
def test_the_limits_themselves_are_allowed(end, tmp_path):
    values, log = tuning(tmp_path, **{name: str(spec[end]) for name, spec in TUNING.items()})
    assert values == {name: spec[end] for name, spec in TUNING.items()} and "is not a number from" not in log


@pytest.mark.parametrize("name", TUNING)
def test_just_outside_the_limits_gives_the_default(name, monkeypatch):
    _, default, low, high = TUNING[name]
    kind = type(default)
    for value in (low - 1, high + 1):
        monkeypatch.setenv(name, str(value))
        assert vt._env_number(kind, name, default, low, high) == default


def test_a_whole_number_is_not_rounded_silently(monkeypatch, caplog):
    monkeypatch.setenv("URBANFLOW_MIN_ZONE_HITS", "2.5")
    assert vt._env_int("URBANFLOW_MIN_ZONE_HITS", 2, 1, 100) == 2 and "URBANFLOW_MIN_ZONE_HITS" in caplog.text


def test_the_simulation_launchers_keep_their_settings(tmp_path):
    for launcher in BACKEND.glob("run-backend-sim*.bat"):
        wanted = dict(re.findall(r'^set "?(URBANFLOW_[A-Z_]+)=([0-9.]+)"?\s*$', launcher.read_text(), re.M))
        wanted = {k: v for k, v in wanted.items() if k in TUNING}
        assert wanted, launcher.name
        values, log = tuning(tmp_path, **wanted)
        assert {k: float(v) for k, v in wanted.items()} == {k: values[k] for k in wanted} and "is not a number from" not in log


@pytest.mark.parametrize("module", ["main", "ipc_worker"])
def test_the_programs_start_with_every_number_broken(module, tmp_path):
    names = set(TUNING)
    for source in [*BACKEND.glob("*.py"), *(BACKEND / "services").glob("*.py")]:
        names |= set(re.findall(r'"(URBAN_?FLOW_[A-Z_]*(?:SECONDS|ENTRIES|JOBS|THREADS))"', source.read_text(encoding="utf-8")))
    assert len(names) > len(TUNING) + 5
    result = start(module, tmp_path, **dict.fromkeys(names, "broken"))
    assert result.returncode == 0, result.stderr[-1500:]


@pytest.mark.parametrize("entries, ttl", [("x", "y"), ("-5", "nan"), ("", "")])
def test_the_desktop_engine_keeps_its_limits(entries, ttl, monkeypatch):
    import ipc_worker

    monkeypatch.setenv("URBAN_FLOW_MAX_CANCEL_ENTRIES", entries)
    monkeypatch.setenv("URBAN_FLOW_CANCEL_TTL_SECONDS", ttl)
    registry = next(c for c in vars(ipc_worker).values() if isinstance(c, type) and "ttl_seconds" in getattr(c.__init__, "__code__", start.__code__).co_varnames)()
    assert (registry.max_entries, registry.ttl_seconds) == (10000, 300.0)
