# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Unified Desktop Application Launcher for Urban Flow.
Supports both classic Electron runtime and Windows 11 Smart App Control (SAC) compliant mode.
When Smart App Control is enforced, custom unsigned binaries (such as electron.exe)
are blocked at the kernel level; this launcher automatically falls back to Microsoft-signed
Edge App mode running against the local Python backend, providing a native, seamless,
borderless desktop experience without requiring any security degradation.
"""

from __future__ import annotations

import atexit
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
SIMULATOR_DIR = ROOT_DIR / "simulator"
PORT = 8000
SIM_PORT = 8765
HEALTH_URL = f"http://127.0.0.1:{PORT}/api/health"
SIM_HEALTH_URL = f"http://127.0.0.1:{SIM_PORT}/api/v1/bridge/health"
APP_URL = f"http://127.0.0.1:{PORT}/"

_MANAGED_PROCS: list[subprocess.Popen] = []

# With these settings Python, uvicorn, Node.js or Electron load other code, or start as a different program (UF-17)
_LOADER_SETTINGS = re.compile(
    r"PYTHON(PATH|HOME|STARTUP|INSPECT|USERBASE|BREAKPOINT|EXECUTABLE|PLATLIBDIR|WARNINGS)|UVICORN_.*|NODE_OPTIONS|NODE_PATH|ELECTRON_RUN_AS_NODE"
)
_SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|PRIVATE_?KEY|API_?KEY|ACCESS_?KEY|CREDENTIAL|_PFX")
_BLOCKED_BY_WINDOWS = {1260, 4551}  # group policy, Smart App Control
_BLOCKED_RETRY_SECONDS = 7 * 24 * 3600


class LauncherError(Exception):
    """A start problem. The text is shown to the user, so it never contains settings or command lines."""


def child_env(*needed_secrets: str, **extra: str) -> dict[str, str]:
    """The environment for a program that the launcher starts: normal settings, and only the secrets it needs (UF-17)."""
    env = {
        name: value
        for name, value in os.environ.items()
        if name.upper() in needed_secrets
        or not (_LOADER_SETTINGS.fullmatch(name.upper()) or _SECRET_NAME.search(name.upper()))
    }
    env.update(extra)
    return env


def app_data_dir() -> Path:
    """Folder for the launcher's own files. LOCALAPPDATA is used only if it is a real, complete folder path."""
    base = Path(os.environ.get("LOCALAPPDATA", ""))
    return (base if base.is_absolute() and base.is_dir() else ROOT_DIR) / "Urban Flow"


def show_error(message: str) -> None:
    if sys.stderr is not None:
        print(f"[ERROR] {message}", file=sys.stderr)
    elif sys.platform == "win32":  # pythonw.exe has no console
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Urban Flow", 0x10)


def missing_files_problem(simulator_wanted: bool) -> str | None:
    """What to tell the user about an incomplete installation. The simulator counts only if it is started too."""
    ok, missing = verify_critical_assets()
    if not simulator_wanted:
        missing = [name for name in missing if Path(name).parts[0] != SIMULATOR_DIR.name]
    if ok or not missing:
        return None
    return "This copy of Urban Flow is not complete. Missing:\n" + "\n".join(missing) + "\nPlease install or extract it again."


def verify_critical_assets() -> tuple[bool, list[str]]:
    """Verify required YOLO weights, backend, frontend dist, and 3D simulator assets exist."""
    required = [
        BACKEND_DIR / "main.py",
        BACKEND_DIR / "yolov8n.pt",
        FRONTEND_DIR / "dist" / "client" / "index.html",
        SIMULATOR_DIR / "main" / "game.py",
        SIMULATOR_DIR / "web" / "index.html",
        SIMULATOR_DIR / "web" / "vendor" / "three.min.js",
    ]
    missing = [str(p.relative_to(ROOT_DIR)) for p in required if not p.is_file()]
    return len(missing) == 0, missing


def _check_http_health(url: str, headers: dict | None = None) -> bool:
    try:
        hdrs = {"User-Agent": "UrbanFlow-Launcher"}
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def _provision_bridge_token() -> str:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from sim_bridge_contracts import get_or_create_bridge_token
    return get_or_create_bridge_token()


def is_backend_healthy() -> bool:
    return _check_http_health(HEALTH_URL)


def is_simulator_healthy(bridge_token: str | None = None) -> bool:
    hdrs = {"X-UrbanFlow-Bridge-Token": bridge_token} if bridge_token else None
    return _check_http_health(SIM_HEALTH_URL, headers=hdrs)


def stop_services() -> None:
    """Gracefully terminate child backend and simulator processes on exit."""
    for proc in list(_MANAGED_PROCS):
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
    _MANAGED_PROCS.clear()


atexit.register(stop_services)
for _sig in (getattr(signal, "SIGINT", None), getattr(signal, "SIGTERM", None)):
    if _sig is not None:
        try:
            signal.signal(_sig, lambda *_args: (stop_services(), sys.exit(0)))
        except Exception:
            pass


def signed_in_url() -> str:
    """
    App address with a one-time sign-in code (UF-01). Made by the backend's own Python, which has its packages.
    If that fails the plain address still opens, and the page explains how to sign in.
    """
    try:
        result = subprocess.run(
            [find_python(), str(BACKEND_DIR / "session_auth.py"), "link", "--base", APP_URL],
            cwd=str(BACKEND_DIR),
            env=child_env("URBAN_FLOW_API_TOKEN"),
            capture_output=True,
            text=True,
            timeout=30.0,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        url = result.stdout.strip()
        if result.returncode == 0 and url.startswith(APP_URL + "#login="):
            return url
    except (OSError, subprocess.SubprocessError):
        pass
    return APP_URL


def find_python() -> str:
    candidates = [
        BACKEND_DIR / "python" / "python.exe",
        BACKEND_DIR / "python" / "pythonw.exe",
        BACKEND_DIR / ".venv" / "Scripts" / "python.exe",
        Path(sys.executable),
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return sys.executable


def start_simulator(bridge_token: str | None = None) -> subprocess.Popen | None:
    """Start the integrated 3D TrafficSimulation server bound strictly to 127.0.0.1."""
    sim_entry = SIMULATOR_DIR / "main" / "game.py"
    if not sim_entry.is_file():
        return None
    tok = bridge_token or _provision_bridge_token()
    if is_simulator_healthy(tok):
        return None

    py_exe = find_python()
    env = child_env(URBANFLOW_BRIDGE_TOKEN=tok)
    creationflags = 0x00000008 | 0x00000200 | 0x08000000 if sys.platform == "win32" else 0
    proc = subprocess.Popen(
        [py_exe, str(sim_entry), "--no-browser", "--port", str(SIM_PORT)],
        cwd=str(SIMULATOR_DIR),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    _MANAGED_PROCS.append(proc)

    deadline = time.time() + 15.0
    while time.time() < deadline:
        if is_simulator_healthy(tok):
            return proc
        time.sleep(0.25)
    return proc


def start_backend(bridge_token: str | None = None) -> subprocess.Popen | None:
    if is_backend_healthy():
        return None

    py_exe = find_python()
    env = child_env("URBAN_FLOW_API_TOKEN", "URBANFLOW_BRIDGE_TOKEN")
    if bridge_token:
        env["URBANFLOW_BRIDGE_TOKEN"] = bridge_token
    # DETACHED_PROCESS (0x8) | CREATE_NEW_PROCESS_GROUP (0x200) | CREATE_NO_WINDOW (0x08000000)
    creationflags = 0x00000008 | 0x00000200 | 0x08000000 if sys.platform == "win32" else 0

    cmd = [
        py_exe,
        "-m",
        "uvicorn",
        "main:app",
        "--app-dir",
        str(BACKEND_DIR),
        "--host",
        "127.0.0.1",
        "--port",
        str(PORT),
        "--no-proxy-headers",  # see UF-09 in SECURITY.md
    ]

    proc = subprocess.Popen(
        cmd,
        cwd=str(BACKEND_DIR),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    _MANAGED_PROCS.append(proc)

    deadline = time.time() + 45.0
    while time.time() < deadline:
        if is_backend_healthy():
            return proc
        if proc.poll() is not None:
            raise LauncherError(
                "The Urban Flow backend stopped while starting. Port 8000 may be in use, or a file is missing.\n"
                "Start backend\\run-backend.bat to see the reason."
            )
        time.sleep(0.3)

    return proc


def _program_stamp(program: Path) -> str:
    info = program.stat()
    return f"{info.st_size}:{info.st_mtime_ns}"


def _still_blocked(marker: Path, program: Path) -> bool:
    """A block by Windows counts for this very program and for a week, not for ever (FL-4)."""
    try:
        age = time.time() - marker.stat().st_mtime
        return 0 <= age < _BLOCKED_RETRY_SECONDS and marker.read_text(encoding="utf-8") == _program_stamp(program)
    except (OSError, ValueError):
        return False


def try_launch_electron() -> subprocess.Popen | None:
    marker_dir = app_data_dir()
    # Older versions also wrote ".electron_sac_blocked" after a slow start, so that file is no longer trusted (UF-17)
    sac_marker = marker_dir / ".electron_blocked_by_windows"
    electron_candidates = [
        FRONTEND_DIR / "node_modules" / "electron" / "dist" / "electron.exe",
        ROOT_DIR / "node_modules" / "electron" / "dist" / "electron.exe",
    ]
    electron_exe = None
    for cand in electron_candidates:
        if cand.is_file():
            electron_exe = cand
            break

    if not electron_exe:
        return None
    if os.environ.get("URBANFLOW_FORCE_ELECTRON") != "1" and _still_blocked(sac_marker, electron_exe):
        return None

    env = child_env("URBAN_FLOW_API_TOKEN", "URBANFLOW_BRIDGE_TOKEN")
    try:
        # Check whether Smart App Control blocks this binary
        try:
            test_proc = subprocess.run([str(electron_exe), "--version"], env=env, capture_output=True, timeout=10.0)
            if test_proc.returncode != 0:
                return None
        except subprocess.TimeoutExpired:
            pass  # a slow computer, not a blocked program

        return subprocess.Popen([str(electron_exe), str(FRONTEND_DIR)], cwd=str(FRONTEND_DIR), env=env)
    except OSError as exc:
        if getattr(exc, "winerror", None) in _BLOCKED_BY_WINDOWS:
            try:
                marker_dir.mkdir(parents=True, exist_ok=True)
                sac_marker.write_text(_program_stamp(electron_exe), encoding="utf-8")
            except OSError:
                pass
        return None


def find_edge() -> str | None:
    """
    Microsoft Edge in the program folders that Windows itself names. It gets the one-time sign-in code, so PATH, the
    current folder and environment variables must not decide which program that is (UF-17).
    """
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        ) as key:
            for name in ("ProgramFilesDir (x86)", "ProgramFilesDir"):
                try:
                    folder = winreg.QueryValueEx(key, name)[0]
                except OSError:
                    continue
                edge = Path(folder) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
                if edge.is_file():
                    return str(edge)
    except OSError:
        pass
    return None


def launch_edge_app(url: str = APP_URL) -> subprocess.Popen | None:
    edge = find_edge()
    if edge is None:
        return None
    profile_dir = app_data_dir() / "edge-app-profile"
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        profile_dir = ROOT_DIR / ".edge-app-profile"
    try:
        return subprocess.Popen(
            [
                edge,
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--window-size=1280,850",
            ],
            env=child_env(),
        )
    except OSError:
        return None


def launch_fallback_browser(url: str = APP_URL):
    webbrowser.open(url)


def main() -> int:
    # 1. Attempt classic Electron first (works when SAC is in evaluation or disabled)
    # Only spawn uvicorn web server if Electron is unavailable or blocked, avoiding duplicate Python processes.
    electron_proc = try_launch_electron()
    if electron_proc:
        electron_proc.wait()
        return 0

    # 2. Start local FastAPI backend and launch Microsoft Edge App mode. Windows protections stay on, nothing is unblocked.
    with_simulator = os.environ.get("URBANFLOW_START_SIMULATOR") == "1"
    problem = missing_files_problem(with_simulator)
    if problem:
        show_error(problem)
        return 1
    bridge_token = None
    if with_simulator:
        try:
            bridge_token = _provision_bridge_token()
            start_simulator(bridge_token)
        except (ValueError, RuntimeError, OSError):  # the rest of the app works without the simulator (FL-3)
            show_error("The simulator was not started, because its key could not be read or saved.")
    try:
        start_backend(bridge_token)
    except LauncherError as exc:
        show_error(str(exc))
        return 1
    url = signed_in_url()
    edge_proc = launch_edge_app(url)
    if edge_proc is not None:
        edge_proc.wait()
        # Edge may hand off to an existing browser process and exit while the window stays open.
        # Keep the detached backend alive unless explicitly requested otherwise.
        if os.environ.get("URBANFLOW_STOP_ON_EDGE_EXIT") != "1":
            _MANAGED_PROCS.clear()
    else:
        # 3. Fallback to default system browser and keep services alive
        launch_fallback_browser(url)
        _MANAGED_PROCS.clear()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
