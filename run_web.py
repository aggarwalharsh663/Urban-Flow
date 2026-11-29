# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Harsh Aggarwal <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Harsh Aggarwal
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Harsh Aggarwal.

import os
import sys
import time
import threading
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))
os.chdir(str(BACKEND_DIR))

def launch_browser():
    time.sleep(1.2)
    webbrowser.open("http://127.0.0.1:8000/")

if __name__ == "__main__":
    import uvicorn
    threading.Thread(target=launch_browser, daemon=True).start()
    uvicorn.run("main:app", host="127.0.0.1", port=8000, log_level="info")
