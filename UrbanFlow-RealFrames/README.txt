Real-camera frame picker (step 1 of training Urban Flow on your own cameras)

1. Put the real camera videos (mp4/mov/avi/mkv) into the folder "videos" (created on first run).
2. Double-click "Extract frames.bat".  It needs Python with OpenCV (cv2); the Urban Flow backend
   python already has it:  <Urban Flow>\backend\python\python.exe extract_frames.py videos
3. Zip the "frames" folder and send it to Claude.

Tips for good training frames
  - Use footage from each real junction and camera you will deploy on.
  - Include different times of day, rain, heavy traffic and empty roads.
  - Up to 150 frames per video is plenty; they are spread over the whole video and blurry or
    duplicate frames are dropped.
Only use footage you are allowed to use.
