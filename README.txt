============================================================
 URBAN FLOW - ADAPTIVE TRAFFIC SIGNAL CONTROL SYSTEM
 Standalone Edition
============================================================

HOW TO USE (NO INSTALLATION REQUIRED):

1. Double-click "Run Urban Flow.bat" to start the app immediately.
   (The window will open with the local YOLOv8 model and 4-direction
    video analysis ready).

2. (Optional) Double-click "Create Desktop Shortcut.bat" to place
   an "Urban Flow" icon on your Windows Desktop.

------------------------------------------------------------
Features Included:
- PyTorch + Ultralytics YOLOv8 with their own Python, if the package
  was built with the folder backend\python. Without it, Python 3.10 or
  newer must be installed.
- Included models: urbanflow_india (used first) and yolov8n. Larger models (yolov8s, yolov8m) are used
  only if the package contains them.
- 4-Direction Traffic Video Mode (North, South, East, West)
- Batch Video Selection ("Choose All Clips at Once")
- Vehicle tracking & adaptive signal timing. Cameras are not calibrated:
  check the counts before you use a plan.
- Photos and videos are analysed on this computer, without internet.
  Only the VIT live simulation loads extras (street and satellite maps,
  fonts, some effects) from the internet.
- Prototype. It does not control real traffic lights.
============================================================
