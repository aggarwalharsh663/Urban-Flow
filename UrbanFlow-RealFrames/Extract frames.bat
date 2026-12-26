@echo off
cd /d "%~dp0"
echo Put your real camera videos in the folder "videos" next to this file, then press a key.
if not exist videos mkdir videos
pause
python extract_frames.py videos --every 1.0 --max 150 --out frames
echo.
echo Finished. Frames are in the "frames" folder. Zip that folder and send it to Claude.
pause
