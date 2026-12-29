# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import os
import sys
import threading
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))
os.chdir(str(BACKEND_DIR))

def launch_browser():
    from session_auth import login_url  # one-time sign-in address (UF-01)

    webbrowser.open(login_url("http://127.0.0.1:8000"))

if __name__ == "__main__":
    import uvicorn

    class Server(uvicorn.Server):
        """Opens the browser only when this server has the port. Another program there must not get the code (UF-17)."""

        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                threading.Thread(target=launch_browser, daemon=True).start()

    server = Server(uvicorn.Config("main:app", host="127.0.0.1", port=8000, log_level="info", proxy_headers=False))  # see UF-09 in SECURITY.md
    server.run()
    sys.exit(0 if server.started else 3)
