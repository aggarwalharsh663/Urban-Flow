# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-17: launchers must not run code from folder names, from the current folder or from settings of other programs."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import launch_app

CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
windows = pytest.mark.skipif(sys.platform != "win32" or not CSC.is_file(), reason="needs Windows and its C# compiler")

# Writes down how it was started: arguments, folder and a few settings
RECORDER = r"""
using System; using System.IO; using System.Reflection;
class P { static int Main(string[] a) {
  string s = Path.GetFileName(Assembly.GetEntryAssembly().Location) + "|" + string.Join("~", a) + "|" + Environment.CurrentDirectory;
  foreach (string n in new[] { "ELECTRON_RUN_AS_NODE", "NODE_OPTIONS", "YOLO_MODEL_PATH", "CUSTOM_TRUSTED_MODEL_SHA256" }) s += "|" + Environment.GetEnvironmentVariable(n);
  File.AppendAllText(Environment.GetEnvironmentVariable("RECORD"), s + "\n");
  if (a.Length > 1 && a[0] == "-c") Console.WriteLine("dev-token");
  return Environment.GetEnvironmentVariable("FAIL") == null ? 0 : 7; } }
"""
FOLDERS = ["plain", "a!b", "R&D (1)", "O'Neil", "x';ni PWNED;'", "x');open('PWNED','w');('", "100%TEMP%", "a^b"]


@pytest.fixture(scope="module")
def recorder(tmp_path_factory):
    folder = tmp_path_factory.mktemp("rec")
    (folder / "r.cs").write_text(RECORDER)
    subprocess.run([str(CSC), "/nologo", f"/out:{folder / 'r.exe'}", str(folder / "r.cs")], check=True, capture_output=True)
    return folder / "r.exe"


def place(source: Path, *targets: Path):
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, target)


def start(script: Path, record: Path, path: str = "", **settings):
    env = {**os.environ, "RECORD": str(record), **settings}
    if path:
        env["PATH"] = path + ";" + env["PATH"]
    # Started from its own folder, so that the calling command line does not change special characters
    return subprocess.run(f'cmd /d /s /c "".\\{script.name}""', env=env, cwd=script.parent, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)


def recorded(record: Path):
    return [line.split("|") for line in record.read_text().splitlines()] if record.is_file() else []


# --- Folder names ---
@windows
@pytest.mark.parametrize("name", ["create-shortcut.bat", "Create Desktop Shortcut.bat"])
@pytest.mark.parametrize("folder", FOLDERS)
def test_shortcut_scripts_do_not_run_the_folder_name(tmp_path, folder, name):
    app, desktop = tmp_path / folder, tmp_path / "desk"
    desktop.mkdir()
    (app / "frontend/node_modules/electron/dist").mkdir(parents=True)
    (app / "frontend/node_modules/electron/dist/electron.exe").write_bytes(b"MZ")
    text = (ROOT / name).read_text(encoding="utf-8")
    changed = re.sub(r"\[(System\.)?Environment\]::GetFolderPath\('Desktop(Directory)?'\)", "$env:TEST_DESKTOP", text)
    assert changed != text  # the test must never touch the real Desktop
    (app / name).write_text(changed, encoding="utf-8")
    result = start(app / name, tmp_path / "record", TEST_DESKTOP=str(desktop))
    assert not list(tmp_path.rglob("PWNED")), "a part of the folder name ran as code"
    assert result.returncode == 0, result.stdout + result.stderr
    if "%" in folder:
        return  # Windows itself replaces %NAME% inside shortcuts
    show = "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:L); [Console]::OutputEncoding=[Text.Encoding]::UTF8; $s.TargetPath; $s.Arguments; $s.WorkingDirectory"
    lines = subprocess.run(["powershell", "-NoProfile", "-Command", show], env={**os.environ, "L": str(desktop / "Urban Flow.lnk")},
                           capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
    front = app / "frontend"
    assert lines == [str(front / "node_modules/electron/dist/electron.exe"), f'"{front}"', str(front)]


@windows
@pytest.mark.parametrize("folder", FOLDERS)
def test_backend_launchers_work_in_any_folder(tmp_path, folder, recorder):
    backend, record = tmp_path / folder / "backend", tmp_path / "record"
    place(recorder, backend / "python/python.exe")
    for name in ("run-backend.bat", "run-backend-simulation-model.bat", "run-backend-sim-trained.bat"):
        place(ROOT / "backend" / name, backend / name)
        assert start(backend / name, record).returncode == 0
    runs = recorded(record)
    assert len(runs) == 3 and not list(tmp_path.rglob("PWNED"))
    for run in runs:
        assert run[1].startswith("-m~uvicorn~main:app~--host~127.0.0.1") and Path(run[2]) == backend


@windows
@pytest.mark.parametrize("folder", FOLDERS)
def test_start_and_frontend_launchers_work_in_any_folder(tmp_path, folder, recorder):
    app, record, tools = tmp_path / folder, tmp_path / "record", tmp_path / "tools"
    place(recorder, app / "backend/python/python.exe", tools / "node.exe")
    # A file of its own: npm and the sign-in helper run at the same time, and Windows lets only one write to a file
    (tools / "npm.cmd").write_text("@echo npm %*>>\"%RECORD%.npm\"\n")
    (app / "frontend/node_modules/.bin").mkdir(parents=True)
    (app / "frontend/node_modules/.bin/vite.cmd").touch()
    (app / "frontend/package.json").touch()
    place(ROOT / "frontend/run-frontend.bat", app / "frontend/run-frontend.bat")
    text = (ROOT / "start.bat").read_text(encoding="utf-8")
    changed = re.sub(r'start "Urban Flow - \w+" (/D "[^"]+") cmd /k', r'start "" /b /wait \1 cmd /c', text)  # no windows that stay open
    assert changed.count("/b /wait") == 2
    (app / "start.bat").write_text(changed, encoding="utf-8")
    result = start(app / "start.bat", record, str(tools), URBAN_FLOW_DEV_PROXY_AUTH="1")
    assert result.returncode == 0 and not list(tmp_path.rglob("PWNED")), result.stdout + result.stderr
    text = (tmp_path / "record.npm").read_text()
    runs = [r for r in recorded(record) if r[0] == "python.exe"]
    server = next(r for r in runs if "uvicorn" in r[1])
    assert Path(server[2]) == app / "backend" and "--host~127.0.0.1" in server[1]
    token = next(r for r in runs if "get_or_create_api_token" in r[1])
    assert folder == "plain" or folder not in token[1]
    assert any("session_auth.py~open" in r[1] for r in runs)
    assert "npm run dev -- --host 127.0.0.1 --port 5174 --strictPort" in text


@windows
@pytest.mark.parametrize("folder", FOLDERS)
def test_the_demo_launcher_works_in_any_folder(tmp_path, folder, recorder):
    app, record = tmp_path / folder, tmp_path / "record"
    place(recorder, app / "backend/python/python.exe")
    place(ROOT / "Start VIT Demo.bat", app / "Start VIT Demo.bat")
    assert start(app / "Start VIT Demo.bat", record).returncode == 0
    (run,) = recorded(record)
    assert run[1] == "run_vit_demo.py" and Path(run[2]) == app and not list(tmp_path.rglob("PWNED"))


# --- The other batch and Windows launchers ---
@windows
def test_model_settings_do_not_stay_in_the_window(tmp_path, recorder):
    backend, record = tmp_path / "backend", tmp_path / "record"
    place(recorder, backend / "python/python.exe")
    names = ("run-backend.bat", "run-backend-simulation-model.bat", "run-backend-sim-trained.bat")
    for name in names:
        place(ROOT / "backend" / name, backend / name)
    (tmp_path / "all.bat").write_text("@echo off\n" + "".join(f'call "backend\\{n}"\n' for n in (*names[1:], names[0])))
    start(tmp_path / "all.bat", record, YOLO_MODEL_PATH="", CUSTOM_TRUSTED_MODEL_SHA256="")
    simulation, trained, normal = recorded(record)
    assert Path(simulation[5]) == backend / "simulation_model/urbanflow_junction.pt" and Path(trained[5]) == backend / "urbanflow_sim_trained.pt"
    assert simulation[6] == "" and len(trained[6]) == 64
    assert normal[5:] == ["", ""]


def test_the_simulation_model_is_pinned_and_a_setting_cannot_replace_it(tmp_path, monkeypatch):
    import hashlib

    from security_config import verify_model_integrity

    monkeypatch.delenv("CUSTOM_TRUSTED_MODEL_SHA256", raising=False)
    model = ROOT / "backend/simulation_model/urbanflow_junction.pt"
    if model.is_file():
        assert verify_model_integrity(model)
    fake = tmp_path / "urbanflow_junction.pt"
    fake.write_bytes(b"other content")
    monkeypatch.setenv("CUSTOM_TRUSTED_MODEL_SHA256", hashlib.sha256(b"other content").hexdigest())
    assert not verify_model_integrity(fake)


@windows
def test_desktop_batch_file_clears_electron_settings(tmp_path, recorder):
    place(recorder, tmp_path / "frontend/node_modules/electron/dist/electron.exe")
    place(ROOT / "Urban Flow.bat", tmp_path / "Urban Flow.bat")
    start(tmp_path / "Urban Flow.bat", tmp_path / "record", ELECTRON_RUN_AS_NODE="1", NODE_OPTIONS="--require evil.js")
    wait_for(tmp_path / "record")
    run = recorded(tmp_path / "record")[0]
    assert run[3:5] == ["", ""] and run[1].endswith("frontend")


def wait_for(path: Path):
    import time

    for _ in range(100):
        if path.is_file() and path.stat().st_size:
            return
        time.sleep(0.1)
    raise AssertionError("the program was not started")


@windows
@pytest.mark.parametrize("code", [0, 1])
def test_run_urban_flow_reports_a_failure(tmp_path, code):
    place(ROOT / "Run Urban Flow.bat", tmp_path / "Run Urban Flow.bat")
    (tmp_path / "launch_app.py").write_text(f"raise SystemExit({code})")
    env = {"PATH": str(Path(sys.executable).parent) + r";C:\Windows\System32"}
    assert start(tmp_path / "Run Urban Flow.bat", tmp_path / "record", **env).returncode == code


@windows
def test_windows_launcher_forwards_no_arguments_or_settings(tmp_path, recorder):
    """Started as a real program. Its folder has no Urban Flow.vbs, so it starts Electron itself."""
    exe, record = tmp_path / "Urban Flow Test.exe", tmp_path / "record"
    source = (ROOT / "launcher.cs").read_text(encoding="utf-8")
    # The test program must not find or activate an Urban Flow that is really running
    source = source.replace("if (ActivateExistingInstance(appDir))", "if (false)").replace("UrbanFlow_Application_SingleInstance", f"T{os.getpid()}")
    (tmp_path / "l.cs").write_text(source, encoding="utf-8")
    subprocess.run([str(CSC), "/nologo", "/target:winexe", f"/out:{exe}", str(tmp_path / "l.cs")], check=True, capture_output=True)
    place(recorder, tmp_path / "frontend/node_modules/electron/dist/electron.exe")
    env = {**os.environ, "RECORD": str(record), "ELECTRON_RUN_AS_NODE": "1", "NODE_OPTIONS": "--require evil.js"}
    subprocess.run([str(exe), "--inspect=0.0.0.0:9229", "--gpu-launcher=calc.exe"], env=env, timeout=30)
    wait_for(record)
    name, args, folder, *settings = recorded(record)[0]
    assert (name, args, folder) == ("electron.exe", str(tmp_path / "frontend"), str(tmp_path / "frontend"))
    assert settings[:2] == ["", ""]


def test_windows_launcher_does_not_recommend_a_downloaded_installer():
    text = (ROOT / "launcher.cs").read_text(encoding="utf-8")
    candidates = text[text.index("candidateInstallerPaths = new"):text.index("string foundInstaller")]
    assert re.findall(r"Path\.Combine\((\w+)", candidates) == ["appDir"]


def test_campus_simulation_is_not_offered_to_the_network():
    start_bat = (ROOT / "vit_sim/start.bat").read_text(encoding="utf-8")
    launch_py = (ROOT / "vit_sim/launch.py").read_text(encoding="utf-8")
    launch_cjs = (ROOT / "vit_sim/launch.cjs").read_text(encoding="utf-8")
    assert "0.0.0.0" not in start_bat + launch_py + launch_cjs
    assert "launch.py" in start_bat and "launch.cjs" in start_bat
    assert "('127.0.0.1',0)" in launch_py or "('127.0.0.1', 0)" in launch_py
    assert ".listen(0,'127.0.0.1'" in launch_cjs or ".listen(0, '127.0.0.1'" in launch_cjs


# --- launch_app.py ---
@pytest.fixture
def launched(monkeypatch):
    """Collects what would be started."""
    calls = []

    class Process:
        returncode = None

        def poll(self):
            return self.returncode

    def popen(command, **options):
        calls.append((command, options))
        return Process()

    monkeypatch.setattr(launch_app.subprocess, "Popen", popen)
    monkeypatch.setattr(launch_app, "_MANAGED_PROCS", [])
    calls_and_class = type("Launched", (), {"calls": calls, "Process": Process})
    return calls_and_class


@windows
def test_edge_is_not_taken_from_the_current_folder_or_path(tmp_path, monkeypatch, launched):
    for folder in ("here", "inpath", "programs/Microsoft/Edge/Application"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "msedge.exe").write_bytes(b"MZ")
    monkeypatch.chdir(tmp_path / "here")
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "inpath") + ";" + os.environ["PATH"])
    for name in ("ProgramFiles", "ProgramFiles(x86)"):
        monkeypatch.setenv(name, str(tmp_path / "programs"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    launch_app.launch_edge_app("http://127.0.0.1:8000/#login=code")
    for command, _ in launched.calls:  # none if Edge is not installed; the default browser is used then
        assert Path(command[0]).is_absolute() and not Path(command[0]).is_relative_to(tmp_path)


def test_without_edge_nothing_named_msedge_is_started(monkeypatch, launched):
    monkeypatch.setattr(launch_app, "find_edge", lambda: None)
    assert launch_app.launch_edge_app("http://127.0.0.1:8000/") is None and launched.calls == []


HOSTILE = {"PYTHONPATH": "x", "PYTHONHOME": "x", "PythonStartup": "x", "UVICORN_RELOAD": "1", "NODE_OPTIONS": "--require x",
           "ELECTRON_RUN_AS_NODE": "1", "GITHUB_TOKEN": "secret", "AWS_SECRET_ACCESS_KEY": "secret",
           "URBAN_FLOW_SIGN_PFX_BASE64": "secret", "URBAN_FLOW_SIGN_PFX_PASSWORD": "secret"}


def test_children_get_only_the_secrets_they_need(tmp_path, monkeypatch, launched):
    for name, value in {**HOSTILE, "URBAN_FLOW_API_TOKEN": "api", "URBAN_FLOW_DATA_DIR": "kept", "YOLO_MODEL_PATH": "kept",
                        "CUSTOM_TRUSTED_MODEL_SHA256": "kept"}.items():
        monkeypatch.setenv(name, value)
    clock = iter(range(0, 9999, 50))
    monkeypatch.setattr(launch_app.time, "time", lambda: next(clock))
    monkeypatch.setattr(launch_app, "is_backend_healthy", lambda: False)
    monkeypatch.setattr(launch_app, "is_simulator_healthy", lambda token=None: False)
    monkeypatch.setattr(launch_app, "find_edge", lambda: "edge")
    monkeypatch.setattr(launch_app, "app_data_dir", lambda: tmp_path)
    (tmp_path / "main").mkdir()
    (tmp_path / "main/game.py").touch()
    monkeypatch.setattr(launch_app, "SIMULATOR_DIR", tmp_path)  # not every copy of the app has the simulator
    launch_app.start_simulator("bridge")
    launch_app.start_backend("bridge")
    launch_app.launch_edge_app("http://127.0.0.1:8000/")
    simulator, backend, edge = (options["env"] for _, options in launched.calls)
    for env in (simulator, backend, edge):
        assert not {n.upper() for n in HOSTILE} & {n.upper() for n in env}
        assert env["YOLO_MODEL_PATH"] == env["CUSTOM_TRUSTED_MODEL_SHA256"] == env["URBAN_FLOW_DATA_DIR"] == "kept"
        assert "PATH" in {n.upper() for n in env}
    assert "URBAN_FLOW_API_TOKEN" not in simulator and simulator["URBANFLOW_BRIDGE_TOKEN"] == "bridge"
    assert backend["URBAN_FLOW_API_TOKEN"] == "api" and backend["URBANFLOW_BRIDGE_TOKEN"] == "bridge"
    assert "URBAN_FLOW_API_TOKEN" not in edge and "URBANFLOW_BRIDGE_TOKEN" not in edge
    for command, options in launched.calls:
        assert isinstance(command, list) and not options.get("shell")
        assert not any(value in str(command) for value in ("secret", "api", "bridge"))


@pytest.mark.parametrize("value", ["", ".", "relative", "C:nodrive", "Z:\\does\\not\\exist"])
def test_a_wrong_localappdata_is_not_used(value, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "relative").mkdir()
    monkeypatch.setenv("LOCALAPPDATA", value)
    assert launch_app.app_data_dir() == launch_app.ROOT_DIR / "Urban Flow"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert launch_app.app_data_dir() == tmp_path / "Urban Flow"


@pytest.fixture
def electron(tmp_path, monkeypatch):
    exe = tmp_path / "frontend/node_modules/electron/dist/electron.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(launch_app, "FRONTEND_DIR", tmp_path / "frontend")
    monkeypatch.setattr(launch_app, "app_data_dir", lambda: tmp_path / "data")
    monkeypatch.delenv("URBANFLOW_FORCE_ELECTRON", raising=False)
    return tmp_path / "data"


def test_a_slow_start_does_not_switch_the_desktop_app_off(electron, monkeypatch, launched):
    """Before, one slow start moved the user to the browser version for ever."""
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("electron", 10)

    monkeypatch.setattr(launch_app.subprocess, "run", slow)
    electron.mkdir()
    (electron / ".electron_sac_blocked").write_text("1")  # left by the old version
    assert launch_app.try_launch_electron() is not None and len(launched.calls) == 1
    assert [p.name for p in electron.iterdir()] == [".electron_sac_blocked"]


def test_a_program_blocked_by_windows_is_remembered(electron, monkeypatch, launched):
    calls = []

    def blocked(*args, **kwargs):
        calls.append(args)
        error = OSError("blocked")
        error.winerror = 4551
        raise error

    monkeypatch.setattr(launch_app.subprocess, "run", blocked)
    assert launch_app.try_launch_electron() is None and launch_app.try_launch_electron() is None
    assert len(calls) == 1 and launched.calls == []


def test_a_backend_that_stops_is_reported_without_details(monkeypatch, launched, capsys):
    launched.Process.returncode = 1
    monkeypatch.setenv("URBAN_FLOW_API_TOKEN", "value-that-must-not-be-shown")
    monkeypatch.setattr(launch_app, "try_launch_electron", lambda: None)
    monkeypatch.setattr(launch_app, "is_backend_healthy", lambda: False)
    monkeypatch.setattr(launch_app, "signed_in_url", lambda: pytest.fail("no sign-in code without a running backend"))
    assert launch_app.main() == 1
    shown = "".join(capsys.readouterr())
    assert "backend stopped while starting" in shown and "value-that" not in shown and str(ROOT) not in shown


# --- run_web.py ---
@pytest.mark.parametrize("busy", [True, False])
def test_web_mode_opens_the_browser_only_for_its_own_server(tmp_path, busy):
    import socket

    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        port = other.getsockname()[1]
        if busy:
            other.listen()
        else:
            other.close()
        app = tmp_path / "app"
        (app / "backend").mkdir(parents=True)
        (app / "run_web.py").write_text((ROOT / "run_web.py").read_text(encoding="utf-8").replace("port=8000", f"port={port}"), encoding="utf-8")
        (app / "backend/main.py").write_text("async def app(scope, receive, send):\n    pass\n")
        (app / "backend/session_auth.py").write_text(
            "import os, threading\ndef login_url(base):\n    open('opened', 'w').close()\n    threading.Timer(0.5, os._exit, [0]).start()\n    return 'about:blank'\n")
        (app / "webbrowser.py").write_text("def open(url):\n    pass\n")
        result = subprocess.run([sys.executable, str(app / "run_web.py")], capture_output=True, text=True, timeout=60)
    assert (app / "backend/opened").exists() is (not busy)
    assert (result.returncode != 0) is busy, result.stderr
