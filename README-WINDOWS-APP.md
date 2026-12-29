# Urban Flow - Windows Desktop Application

This is the standalone **Windows Desktop Application** conversion of **Urban Flow** (Adaptive Traffic Signal System).

---

## 🚀 How to Run the App

You have three easy ways to launch the Windows app:

1. **Desktop Shortcut**:
   Double-click `Create Desktop Shortcut.bat` once, then use the **`Urban Flow`** icon on your Windows Desktop. The installer makes this icon itself.

2. **Native Executable**:
   Double-click **`Urban Flow.exe`** in this folder.
   * Runs natively as a clean, windowed application with zero console clutter.

3. **Batch Launcher**:
   Double-click **`Run Urban Flow.bat`** in this folder. If Windows blocks the desktop program, it opens the app in Microsoft Edge instead. `Urban Flow.bat` starts only the desktop program.

---

## ✨ Features & Architecture

* **Identical UI & Experience**:
  The user interface is the one of the web app (Dashboard, Analysis, Safety & Limits, charts, cycle timing summaries, and detection views).
* **Native Desktop Window**:
  Runs in its own dedicated, native Windows frame (`1480x920`), auto-hiding menus, with dark theme integration and custom Urban Flow app branding.
* **Automated Background Management**:
  * The desktop window opens no network ports. It starts a Python worker with the local YOLOv8 weights (`urbanflow_india.pt` is included) and talks to it directly.
  * Only the Microsoft Edge version starts the FastAPI backend on port `8000`. That backend keeps running after the window is closed, because Edge may still use it.
  * Closing the desktop window stops its worker. An analysis that hangs inside a video library ends with it.
* **Persistent Uploads & Reports**:
  All uploaded images, annotated bounding box outputs, and calculated reports are saved locally. Uploads are deleted after 24 hours and reports after 72 hours, or earlier if the 500 MB storage is full.
