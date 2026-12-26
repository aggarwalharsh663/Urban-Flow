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
import shutil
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
    env = os.environ.copy()
    env["URBANFLOW_BRIDGE_TOKEN"] = tok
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
    env = os.environ.copy()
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
        time.sleep(0.3)

    return proc


def try_launch_electron() -> subprocess.Popen | None:
    marker_dir = Path(os.environ.get("LOCALAPPDATA", str(ROOT_DIR))) / "Urban Flow"
    sac_marker = marker_dir / ".electron_sac_blocked"
    if sac_marker.is_file() and os.environ.get("URBANFLOW_FORCE_ELECTRON") != "1":
        return None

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

    try:
        # Check whether Smart App Control blocks this binary
        test_proc = subprocess.run(
            [str(electron_exe), "--version"],
            capture_output=True,
            timeout=2.0,
        )
        if test_proc.returncode != 0:
            try:
                marker_dir.mkdir(parents=True, exist_ok=True)
                sac_marker.write_text("1", encoding="utf-8")
            except Exception:
                pass
            return None

        return subprocess.Popen(
            [str(electron_exe), str(FRONTEND_DIR)],
            cwd=str(FRONTEND_DIR),
        )
    except (OSError, subprocess.SubprocessError):
        # Blocked by Smart App Control (WinError 4551)
        try:
            marker_dir.mkdir(parents=True, exist_ok=True)
            sac_marker.write_text("1", encoding="utf-8")
        except Exception:
            pass
        return None


def launch_edge_app() -> subprocess.Popen | None:
    edge_candidates = [
        shutil.which("msedge"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Microsoft", "Edge", "Application", "msedge.exe"),
    ]
    profile_dir = Path(os.environ.get("LOCALAPPDATA", str(ROOT_DIR))) / "Urban Flow" / "edge-app-profile"
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        profile_dir = ROOT_DIR / ".edge-app-profile"
    for candidate in edge_candidates:
        if candidate and os.path.isfile(candidate):
            try:
                return subprocess.Popen([
                    candidate,
                    f"--app={APP_URL}",
                    f"--user-data-dir={profile_dir}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--window-size=1280,850",
                ])
            except Exception:
                pass
    try:
        return subprocess.Popen(["msedge", f"--app={APP_URL}", "--window-size=1280,850"])
    except Exception:
        pass
    return None


def launch_fallback_browser():
    webbrowser.open(APP_URL)


def main():
    # 1. Attempt classic Electron first (works when SAC is in evaluation or disabled)
    # Only spawn uvicorn web server if Electron is unavailable or blocked, avoiding duplicate Python processes.
    electron_proc = try_launch_electron()
    if electron_proc:
        electron_proc.wait()
        return

    # 2. Start local FastAPI backend and launch Microsoft-signed Edge App mode (100% SAC compliant)
    verify_critical_assets()
    sim_proc = None
    bridge_token = None
    if os.environ.get("URBANFLOW_START_SIMULATOR") == "1":
        bridge_token = _provision_bridge_token()
        sim_proc = start_simulator(bridge_token)
    backend_proc = start_backend(bridge_token)
    t_launch = time.time()
    edge_proc = launch_edge_app()
    if edge_proc is not None:
        edge_proc.wait()
        # Edge may hand off to an existing browser process and exit while the window stays open.
        # Keep the detached backend alive unless explicitly requested otherwise.
        if os.environ.get("URBANFLOW_STOP_ON_EDGE_EXIT") != "1":
            _MANAGED_PROCS.clear()
    else:
        # 3. Fallback to default system browser and keep services alive
        launch_fallback_browser()
        _MANAGED_PROCS.clear()


if __name__ == "__main__":
    main()
