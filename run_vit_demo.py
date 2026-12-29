"""Start Urban Flow and open it at the live VIT campus demo."""

import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent / "backend"
BASE = "http://127.0.0.1:8000"
DEMO_URL = f"{BASE}/#vit-live"


def open_demo() -> None:
    """Open the demo in the browser, signed in with a one-time code (UF-01)."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from session_auth import login_url

    webbrowser.open(login_url(BASE, "vit-live"))


def demo_is_running() -> bool:
    try:
        with urllib.request.urlopen(f"{BASE}/vit-sim/urbanflow_bridge.js", timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def port_in_use() -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", 8000)) == 0


def open_when_ready() -> None:
    for _ in range(240):
        if demo_is_running():
            open_demo()
            return
        time.sleep(0.5)


def main() -> int:
    if demo_is_running():
        open_demo()
        return 0
    if port_in_use():
        print("Port 8000 is already used, most likely by another copy of Urban Flow.")
        print("Close that copy, then start this demo again.")
        return 1
    sys.path.insert(0, str(BACKEND_DIR))
    os.chdir(BACKEND_DIR)
    # The demo shows simulation pictures, so it uses the model trained on them. Real photos need the normal app.
    vit_model = BACKEND_DIR / "urbanflow_vit_weather.pt"
    if vit_model.is_file():
        os.environ.setdefault("YOLO_MODEL_PATH", str(vit_model))
    import uvicorn

    print(f"Urban Flow is starting. The browser opens at {DEMO_URL}")
    print("Other browsers can sign in with:  python backend\\session_auth.py open --section vit-live")
    print("Keep this window open during the presentation. Close it to stop.")
    if "--no-browser" not in sys.argv:
        threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("main:app", host="127.0.0.1", port=8000, log_level="warning", server_header=False, proxy_headers=False)  # see UF-09 in SECURITY.md
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
