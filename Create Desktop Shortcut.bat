REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
setlocal
cd /d "%~dp0"

echo Creating Urban Flow shortcut on your Desktop...

REM The folder name goes to PowerShell as a value. Written into the command, a name with an apostrophe could run as code (UF-17).
set "UF_DIR=%CD%\"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "$d = $env:UF_DIR; $ws = New-Object -ComObject WScript.Shell; $desktop = [System.IO.Path]::Combine([System.Environment]::GetFolderPath('DesktopDirectory'), 'Urban Flow.lnk'); $s = $ws.CreateShortcut($desktop); $electron = $d + 'frontend\node_modules\electron\dist\electron.exe'; $frontend = $d + 'frontend'; if (Test-Path -LiteralPath $electron) { $s.TargetPath = $electron; $s.Arguments = [char]34 + $frontend + [char]34; $s.WorkingDirectory = $frontend } else { $s.TargetPath = [System.IO.Path]::Combine([System.Environment]::GetFolderPath('System'), 'wscript.exe'); $s.Arguments = [char]34 + $d + 'Urban Flow.vbs' + [char]34; $s.WorkingDirectory = $d }; if (Test-Path -LiteralPath ($d + 'frontend\public\favicon.ico')) { $s.IconLocation = $d + 'frontend\public\favicon.ico,0' }; $s.Description = 'Urban Flow - Adaptive Traffic Signal System'; $s.Save()"
if errorlevel 1 (
    echo [ERROR] The shortcut could not be created. Start the app with 'Urban Flow.vbs' instead.
    pause
    exit /b 1
)

echo Done! Shortcut 'Urban Flow' has been placed on your Desktop.
ping 127.0.0.1 -n 2 >nul
exit /b 0
