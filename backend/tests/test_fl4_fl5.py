# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
"""FL-4 (launchers) and FL-5 (training scripts)."""
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

import launch_app  # noqa: E402
from security_config import KNOWN_MODEL_HASHES  # noqa: E402


# --- FL-4: missing files ----------------------------------------------------------------------------------------------------
@pytest.fixture
def start(tmp_path, monkeypatch):
    """main() with a complete installation in tmp_path; nothing is really started."""
    for name in ("backend/main.py", "backend/yolov8n.pt", "frontend/dist/client/index.html", "simulator/main/game.py",
                 "simulator/web/index.html", "simulator/web/vendor/three.min.js"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    log = types.SimpleNamespace(shown=[], started=[], root=tmp_path)
    monkeypatch.delenv("URBANFLOW_START_SIMULATOR", raising=False)
    monkeypatch.setattr(launch_app, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(launch_app, "BACKEND_DIR", tmp_path / "backend")
    monkeypatch.setattr(launch_app, "FRONTEND_DIR", tmp_path / "frontend")
    monkeypatch.setattr(launch_app, "SIMULATOR_DIR", tmp_path / "simulator")
    monkeypatch.setattr(launch_app, "try_launch_electron", lambda: None)
    monkeypatch.setattr(launch_app, "show_error", log.shown.append)
    monkeypatch.setattr(launch_app, "_provision_bridge_token", lambda: "t" * 43)
    monkeypatch.setattr(launch_app, "start_simulator", lambda token: log.started.append("simulator"))
    monkeypatch.setattr(launch_app, "start_backend", lambda token: log.started.append("backend"))
    monkeypatch.setattr(launch_app, "signed_in_url", lambda: log.started.append("sign-in code") or "x")
    monkeypatch.setattr(launch_app, "launch_edge_app", lambda url: None)
    monkeypatch.setattr(launch_app, "launch_fallback_browser", lambda url: log.started.append("browser"))
    return log


@pytest.mark.parametrize("missing", ["backend/main.py", "backend/yolov8n.pt", "frontend/dist/client/index.html"])
def test_an_incomplete_installation_is_named_and_not_started(missing, start):
    (start.root / missing).unlink()
    assert launch_app.main() == 1 and start.started == []
    assert len(start.shown) == 1 and str(Path(missing)) in start.shown[0] and str(start.root) not in start.shown[0]


def test_a_complete_installation_starts(start):
    assert launch_app.main() == 0 and start.shown == [] and start.started == ["backend", "sign-in code", "browser"]


def test_the_simulator_files_count_only_if_it_is_started(start, monkeypatch):
    (start.root / "simulator/main/game.py").unlink()
    assert launch_app.main() == 0 and start.shown == []
    monkeypatch.setenv("URBANFLOW_START_SIMULATOR", "1")
    start.started.clear()
    assert launch_app.main() == 1 and start.started == [] and "game.py" in start.shown[0]


# --- FL-4: a block by Windows does not last for ever --------------------------------------------------------------------------
@pytest.fixture
def blocked(tmp_path, monkeypatch):
    exe = tmp_path / "frontend/node_modules/electron/dist/electron.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    monkeypatch.delenv("URBANFLOW_FORCE_ELECTRON", raising=False)
    monkeypatch.setattr(launch_app, "FRONTEND_DIR", tmp_path / "frontend")
    monkeypatch.setattr(launch_app, "ROOT_DIR", tmp_path / "nothing")
    monkeypatch.setattr(launch_app, "app_data_dir", lambda: tmp_path / "data")
    tries = []

    def refuse(*args, **kwargs):
        tries.append(1)
        error = OSError("blocked")
        error.winerror = 4551
        raise error

    monkeypatch.setattr(launch_app.subprocess, "run", refuse)
    assert launch_app.try_launch_electron() is None and launch_app.try_launch_electron() is None and len(tries) == 1
    return types.SimpleNamespace(tries=tries, exe=exe, marker=tmp_path / "data/.electron_blocked_by_windows")


@pytest.mark.parametrize("days, tried_again", [(6, False), (8, True), (-2, True)])
def test_a_block_counts_for_a_week(days, tried_again, blocked):
    then = launch_app.time.time() - days * 86400
    os.utime(blocked.marker, (then, then))
    launch_app.try_launch_electron()
    assert (len(blocked.tries) == 2) is tried_again


def test_a_new_electron_is_tried_at_once(blocked):
    blocked.exe.write_bytes(b"MZ new version")
    launch_app.try_launch_electron()
    assert len(blocked.tries) == 2


def test_the_marker_of_an_older_version_ends_too(blocked):
    blocked.marker.write_text("1")
    launch_app.try_launch_electron()
    assert len(blocked.tries) == 2


# --- FL-4: the parts that earlier fixes already closed -------------------------------------------------------------------------
def test_run_web_opens_the_browser_only_when_its_own_server_has_the_port():
    text = (ROOT / "run_web.py").read_text(encoding="utf-8")
    assert "sleep" not in text and "proxy_headers=False" in text
    assert text.index("await super().startup") < text.index("if self.started") < text.index("target=launch_browser")


def test_updates_and_the_desktop_copy_are_checked():
    update, copy = ((ROOT / name).read_text(encoding="utf-8") for name in ("Apply-Update.bat", "Copy To Desktop.bat"))
    code = "\n".join(line for line in update.splitlines() if not line.startswith("REM"))
    assert not re.search(r"\b(x?copy|robocopy|move)\b", code, re.I) and 'updater.exe" "%PACKAGE%"' in code
    assert "robocopy" not in copy.lower() and "release_packaging.py\" stage" in copy


def test_the_release_notes_do_not_promise_the_simulator():
    if not (ROOT / "RELEASE_NOTES.md").is_file():
        pytest.skip("the release notes are not part of this copy")
    assert "only with `URBANFLOW_START_SIMULATOR=1`" in (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")


# --- FL-5: stock models -----------------------------------------------------------------------------------------------------
KIT = ROOT / "UrbanFlow-SimTraining"
TRAINERS = [p for p in (KIT / "train_sim.py",) if p.is_file()]
needs_scripts = pytest.mark.skipif(not TRAINERS, reason="the training scripts are not part of this copy")


def load(path, monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [str(path), *argv])
    spec = importlib.util.spec_from_file_location("script_" + hashlib.md5(str(path).encode()).hexdigest(), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@needs_scripts
@pytest.mark.parametrize("path", TRAINERS, ids=lambda p: p.parent.name + "/" + p.name)
def test_a_stock_model_is_checked_also_after_a_download(path, tmp_path, monkeypatch):
    script = load(path, monkeypatch)
    assert script.STOCK_SHA256 == {n: KNOWN_MODEL_HASHES[n] for n in ("yolov8n.pt", "yolov8s.pt", "yolov8m.pt")}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(script, "find_weights", lambda name: name)
    downloads = types.ModuleType("ultralytics.utils.downloads")

    def download(name):
        Path(name).write_bytes(b"swapped" if swapped else b"right")
        return name

    downloads.attempt_download_asset = download
    for name in ("ultralytics", "ultralytics.utils"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "ultralytics.utils.downloads", downloads)
    monkeypatch.setitem(script.STOCK_SHA256, "yolov8m.pt", hashlib.sha256(b"right").hexdigest())
    swapped = False
    assert script.trusted_weights("yolov8m.pt") == "yolov8m.pt"
    (tmp_path / "yolov8m.pt").write_bytes(b"swapped here")
    with pytest.raises(SystemExit, match="not the expected file"):
        script.trusted_weights("yolov8m.pt")
    (tmp_path / "yolov8m.pt").unlink()
    swapped = True
    with pytest.raises(SystemExit, match="not the expected file"):
        script.trusted_weights("yolov8m.pt")


@needs_scripts
@pytest.mark.parametrize("path", TRAINERS, ids=lambda p: p.parent.name + "/" + p.name)
def test_another_model_needs_its_checksum(path, tmp_path, monkeypatch):
    script = load(path, monkeypatch)
    mine = tmp_path / "mine.pt"
    mine.write_bytes(b"mine")
    with pytest.raises(SystemExit, match="--model-sha256"):
        script.trusted_weights(str(mine))
    with pytest.raises(SystemExit, match="not the expected file"):
        script.trusted_weights(str(mine), "0" * 64)
    assert script.trusted_weights(str(mine), hashlib.sha256(b"mine").hexdigest().upper()) == str(mine)


@needs_scripts
def test_no_training_script_loads_a_model_by_name():
    for path in [*TRAINERS, ROOT / "VIT_SimTraining/train_vit_sim.py", ROOT / "VIT_SimTraining_Exact/train_exact.py"]:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for argument in re.findall(r"= YOLO\((.*?)\)(?=\.val|$)", text, re.M):  # a stock model, or what this very run has written
            assert argument in ('trusted_weights("yolov8m.pt")', 'trusted_weights("yolov8s.pt")', "weights", "str(weights)", "str(last)", "str(best_pt)"), (path, argument)
        assert not re.search(r"(?<!def )(?<!path = )find_weights\(", text), path


# --- FL-5: the two test scripts ------------------------------------------------------------------------------------------------
CHECKERS = [KIT / "dump_detections.py", KIT / "eval_counting.py"]


def run(script, tmp_path, *args):
    """The real script with a backend that only writes down the pin it was given."""
    services = tmp_path / "app/services"
    services.mkdir(parents=True, exist_ok=True)
    (services / "__init__.py").write_text("")
    (services / "video_tracker.py").write_text("import os\nprint('LOADED', os.environ.get('CUSTOM_TRUSTED_MODEL_SHA256'))\nraise SystemExit(7)\n")
    env = {k: v for k, v in os.environ.items() if k != "CUSTOM_TRUSTED_MODEL_SHA256"}
    return subprocess.run([sys.executable, "-B", str(script), *map(str, args)], capture_output=True, text=True, timeout=60,
                          env={**env, "URBANFLOW_BACKEND": str(tmp_path / "app")})


@needs_scripts
@pytest.mark.parametrize("script", CHECKERS, ids=lambda p: p.name)
def test_a_file_never_confirms_itself(script, tmp_path):
    model = tmp_path / "urbanflow_sim_trained.pt"
    model.write_bytes(b"swapped")
    digest = hashlib.sha256(b"swapped").hexdigest()
    worker = ["--worker", "new"] if script.name == "eval_counting.py" else []

    refused = run(script, tmp_path, model)
    assert refused.returncode == 1 and "was not loaded" in refused.stderr and "LOADED" not in refused.stdout
    if worker:  # the worker gives the expected value on, and the app compares again
        given = run(script, tmp_path, *worker, model)
        assert digest not in given.stdout and "ed7fd7f80125" in given.stdout
    accepted = run(script, tmp_path, *worker, model, "--sha256", digest)
    assert f"LOADED {digest}" in accepted.stdout, accepted.stderr
    for bad in (["--sha256"], ["--sha256", "abc"], ["--sha256", "g" * 64]):
        assert "needs the 64 characters" in run(script, tmp_path, model, *bad).stderr


@needs_scripts
def test_the_kit_and_the_launcher_name_the_same_model():
    pin = re.search(r"SHA256=([0-9a-f]{64})", (ROOT / "backend/run-backend-sim-trained.bat").read_text()).group(1)
    for script in CHECKERS:
        assert f'TRUSTED_SHA256 = "{pin}"' in script.read_text(encoding="utf-8")
    assert "eval_counting.py %*" in (KIT / "Test counting.bat").read_text()
