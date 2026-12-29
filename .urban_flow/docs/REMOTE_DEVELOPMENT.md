# Urban Flow — Remote Development & Cloud Architecture Guide
<!--
  Urban Flow - Adaptive Traffic Signal System
  Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.

  Original Author & Sole Intellectual Property Owner: Urban Flow
  Any additions, modifications, or contributed files to this project automatically
  and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
-->

This document outlines how **Urban Flow** can develop, test, debug, and build **Urban Flow** remotely from any device (phone, tablet, iPad, Chromebook, or another PC) **even when the primary laptop is completely powered off**.

---

## 1. Architectural Overview

When your local laptop is turned off, local processes and hardware ports cannot run. To work remotely with zero dependency on your physical machine, Urban Flow leverages three cloud layers:

```
                  ┌────────────────────────────────────────┐
                  │          Any Remote Device             │
                  │   (Browser, iPad, Phone, Other PC)     │
                  └──────────────────┬─────────────────────┘
                                     │
         ┌───────────────────────────┼───────────────────────────┐
         ▼                           ▼                           ▼
┌──────────────────┐       ┌──────────────────┐        ┌──────────────────┐
│ GitHub Codespaces│       │  Always-On Cloud │        │  GitHub Actions  │
│  (Cloud Dev IDE) │       │   Server / VPS   │        │   Cloud CI/CD    │
├──────────────────┤       ├──────────────────┤        ├──────────────────┤
│ • Full VS Code   │       │ • Runs without   │        │ • Automatic tests│
│ • Python & Node  │       │   your laptop    │        │ • C# Windows EXE │
│ • Ports 8000/5174│       │ • VS Code Tunnel │        │   compilation    │
│ • Zero install   │       │ • Oracle / AWS   │        │ • Zip packaging  │
└──────────────────┘       └──────────────────┘        └──────────────────┘
```

---

## 2. Method 1 (Recommended): GitHub Codespaces — 1-Click Instant Cloud IDE

**Best for:** Daily coding, fixing bugs, running test suites, and viewing frontend/backend output without touching local hardware.

### Features Pre-Configured:
- Pre-configured `.devcontainer/devcontainer.json` and `.devcontainer/post-create.sh`.
- Automated installation of Python 3.13, Node.js 20, OpenCV system binaries (`libgl1`, `ffmpeg`), PyTorch/Ultralytics and the test tools.
- Automatic port forwarding for **Port 8000** (Backend FastAPI API) and **Port 5174** (Frontend Vite web app).
- Personal GitHub accounts have a free monthly allowance; see GitHub's current prices.

### How to Launch (from any browser, phone, or tablet):
1. Navigate to: `https://github.com/aggarwalharsh663/Urban-Flow`
2. Click the green **Code** button -> select the **Codespaces** tab.
3. Click **Create codespace on main**.
4. A full VS Code IDE opens in your web browser. The first start takes longer, because PyTorch is installed.
5. In the terminal, run tests:
   ```bash
   pytest backend/tests
   cd frontend && npm run test -- --run
   ```
6. To run the backend and frontend simultaneously:
   - Terminal 1: `python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000 --no-proxy-headers`
   - Terminal 2: `cd frontend && npm run dev`
   - Terminal 3: `python backend/session_auth.py link --base http://127.0.0.1:5174` prints the sign-in address (valid 2 minutes, once).
   - Open the codespace in **VS Code on a computer**. It forwards port 5174 to that computer, so the sign-in address works there.
   - The `https://...app.github.dev` address of the browser version is a different host. The backend refuses it unless `ALLOWED_HOSTS` and `ALLOWED_ORIGINS` name it. This way has not been tested. Keep forwarded ports **private**.

---

## 3. Method 2: Always-On Dedicated Cloud VPS

**Best for:** A development server that keeps running while your laptop is off.

**Not for public use.** Urban Flow is made for one user on one computer. It has no user accounts and no HTTPS of its own, analyses only files that someone uploads, and has not been tested as a public service. Reach it through an SSH tunnel (step 5) and keep port 8000 closed in the firewall.

### Recommended Providers:
- **Oracle Cloud Infrastructure (OCI) Always Free:** ARM (Ampere) instances; see Oracle's current limits.
- **DigitalOcean / Hetzner / Linode / AWS EC2:** small Linux instances; YOLO needs several GB of memory.

### Setup Steps:
1. SSH into your cloud VM:
   ```bash
   ssh ubuntu@<YOUR_SERVER_IP>
   ```
2. Clone the repository and install dependencies:
   ```bash
   git clone https://github.com/aggarwalharsh663/Urban-Flow.git
   cd Urban-Flow

   # Install system packages for OpenCV and video analysis
   sudo apt-get update && sudo apt-get install -y python3-venv python3-pip libgl1 libglib2.0-0 ffmpeg

   # Set up hermetic virtual environment and install backend requirements
   python3 -m venv .venv
   .venv/bin/pip install --upgrade pip
   .venv/bin/pip install -r backend/requirements.txt
   ```

3. Set up VS Code Remote Tunnel (allows you to code from `vscode.dev`):
   ```bash
   # Detect architecture (ARM64 for Ampere OCI, x64 for standard VMs) and download official VS Code CLI with SSL verification
   ARCH=$(uname -m)
   if [ "$ARCH" = "aarch64" ] || [ "$ARCH" = "arm64" ]; then
       CLI_ARCH="cli-alpine-arm64"
   else
       CLI_ARCH="cli-alpine-x64"
   fi

   curl -sSL "https://code.visualstudio.com/sha/download?build=stable&os=${CLI_ARCH}" --output vscode_cli.tar.gz
   tar -xf vscode_cli.tar.gz
   ./code tunnel --name urbanflow-cloud
   ```
   - Log in once with your GitHub account.
   - Now, you can open `https://vscode.dev/tunnel/urbanflow-cloud` from any device anywhere in the world and have an always-on persistent workstation.

4. Run Backend as a Background Service (`systemd`):
   Create `/etc/systemd/system/urbanflow.service`:
   ```ini
   [Unit]
   Description=Urban Flow Adaptive Signal Engine
   After=network.target

   [Service]
   User=ubuntu
   WorkingDirectory=/home/ubuntu/Urban-Flow
   ExecStart=/home/ubuntu/Urban-Flow/.venv/bin/python3 -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000 --no-proxy-headers
   Restart=always
   RestartSec=5

   [Install]
   WantedBy=multi-user.target
   ```
   Enable and start:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now urbanflow
   ```

5. Open it from your computer through SSH:
   ```bash
   ssh -L 8000:127.0.0.1:8000 ubuntu@<YOUR_SERVER_IP>
   # then, on the server, in the Urban-Flow folder:
   .venv/bin/python backend/session_auth.py link
   ```
   Open the printed address in the browser of your computer.

---

## 4. Method 3: Cloud Windows Build Engine (GitHub Actions)

**Best for:** Building `Urban Flow Setup.exe` and `Urban-Flow-v1.0-Standalone.zip` without needing a Windows machine running.

When you modify code from GitHub Codespaces or your phone:
1. Commit and push your changes to `main`.
2. Go to the **Actions** tab on GitHub: `https://github.com/aggarwalharsh663/Urban-Flow/actions`.
3. Select **Build Windows Deliverables** -> click **Run workflow**.
4. GitHub spins up a clean Microsoft Windows Server runner (`windows-latest`), compiles `launcher.cs`, `setup_form.cs`, and `updater.cs` using native `csc.exe`, packages the standalone zip, and creates the setup executable.
5. Once completed, download the artifact from the run: `Urban-Flow-Windows-UNSIGNED-Development`, or `Urban-Flow-Windows-Signed-Release` for a production run. Do not give the unsigned one to customers (`SECURITY.md`, section 13).

---

## 5. Operating Standards & Security Policies

- **Copyright Integrity:** Every created or edited file must carry Urban Flow's copyright header.
- **Verification Rule:** Before merging or deploying changes, all tests must pass:
  ```bash
  pip install -r backend/requirements-dev.txt
  pytest backend/tests
  pytest simulator/tests
  npm run test --prefix frontend -- --run
  cd frontend && node --test test/*.test.mjs
  ```
