@echo off
title Copy Urban Flow to Desktop
set "SRC=%~dp0"
set "DST=%USERPROFILE%\Desktop\Urban Flow"
echo Copying Urban Flow to "%DST%" ...
robocopy "%SRC%." "%DST%" /E /XD node_modules __pycache__ .venv venv /XF "Copy To Desktop.bat" /NFL /NDL /NP /R:1 /W:1 > "%SRC%copy-to-desktop.log" 2>&1
set RC=%ERRORLEVEL%
echo Exit code: %RC% >> "%SRC%copy-to-desktop.log"
if %RC% LSS 8 (echo Done. The copy is on your Desktop in the folder "Urban Flow".) else (echo Copy had errors. See copy-to-desktop.log)
pause
