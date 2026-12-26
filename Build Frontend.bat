@echo off
cd /d "%~dp0frontend"
echo Building Urban Flow frontend...
call npm run build > "%~dp0build-frontend.log" 2>&1
echo Exit code: %ERRORLEVEL% >> "%~dp0build-frontend.log"
type "%~dp0build-frontend.log"
echo.
echo Done. You can close this window.
pause
