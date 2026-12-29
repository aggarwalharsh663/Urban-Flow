REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo  Urban Flow - Desktop Shortcut Setup
echo ============================================================
echo.

REM The folder name goes to PowerShell as a value. Written into the command, a name with an apostrophe could run as code (UF-17).
set "UF_DIR=%CD%\"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "$d = $env:UF_DIR; $sh = New-Object -ComObject WScript.Shell; $desktop = [Environment]::GetFolderPath('Desktop'); $link = $sh.CreateShortcut($desktop + '\Urban Flow.lnk'); $link.TargetPath = $d + 'frontend\node_modules\electron\dist\electron.exe'; $link.Arguments = [char]34 + $d + 'frontend' + [char]34; $link.WorkingDirectory = $d + 'frontend'; $link.IconLocation = $d + 'frontend\public\favicon.ico,0'; $link.Description = 'Urban Flow - Adaptive Traffic Signal System'; $link.Save(); Write-Host 'Shortcut created on Desktop successfully!'"

if errorlevel 1 (
    echo [ERROR] Could not create Desktop shortcut automatically.
    echo You can start the app directly by double-clicking 'Urban Flow.bat' or 'Urban Flow.vbs'.
    pause
    exit /b 1
)

echo.
echo [SUCCESS] Urban Flow shortcut has been placed on your Desktop.
echo You can now double-click 'Urban Flow' on your Desktop to start the app.
echo.
pause
