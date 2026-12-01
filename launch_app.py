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

import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
PORT = 8000
HEALTH_URL = f"http://127.0.0.1:{PORT}/api/health"
APP_URL = f"http://127.0.0.1:{PORT}/"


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


def is_backend_healthy() -> bool:
    try:
        req = urllib.request.Request(HEALTH_URL, headers={"User-Agent": "UrbanFlow-Launcher"})
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def start_backend() -> subprocess.Popen | None:
    if is_backend_healthy():
        return None

    py_exe = find_python()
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
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )

    deadline = time.time() + 45.0
    while time.time() < deadline:
        if is_backend_healthy():
            return proc
        time.sleep(0.3)

    return proc


def try_launch_electron() -> subprocess.Popen | None:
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
            return None

        return subprocess.Popen(
            [str(electron_exe), str(FRONTEND_DIR)],
            cwd=str(FRONTEND_DIR),
        )
    except (OSError, subprocess.SubprocessError):
        # Blocked by Smart App Control (WinError 4551)
        return None


def launch_edge_app() -> bool:
    edge_candidates = [
        shutil.which("msedge"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Microsoft", "Edge", "Application", "msedge.exe"),
    ]
    for candidate in edge_candidates:
        if candidate and os.path.isfile(candidate):
            try:
                subprocess.Popen([candidate, f"--app={APP_URL}", "--window-size=1280,850"])
                return True
            except Exception:
                pass
    try:
        ret = os.system(f'start "" msedge --app="{APP_URL}" --window-size=1280,850')
        return ret == 0
    except Exception:
        return False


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
    start_backend()
    opened = launch_edge_app()
    if not opened:
        # 3. Fallback to default system browser
        launch_fallback_browser()


if __name__ == "__main__":
    main()
