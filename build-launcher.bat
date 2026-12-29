REM Urban Flow - Adaptive Traffic Signal System
REM Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
REM
REM Original Author & Sole Intellectual Property Owner: Urban Flow
REM Any additions, modifications, or contributed files to this project automatically
REM and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

@echo off
setlocal
cd /d "%~dp0"

set "CSC_EXE=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC_EXE%" (
    set "CSC_EXE=C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
)

if not exist "%CSC_EXE%" (
    echo [ERROR] C# compiler csc.exe was not found.
    exit /b 1
)

echo Compiling Urban Flow.exe with metadata, icons, x64 architecture, and UAC manifest...
"%CSC_EXE%" /nologo /target:winexe /platform:x64 /optimize+ /win32manifest:app.manifest /win32icon:frontend\public\favicon.ico /out:"Urban Flow.exe" launcher.cs
if errorlevel 1 (
    echo [ERROR] Compilation failed.
    exit /b 1
)

echo Urban Flow.exe built successfully.

REM The public key for updates is built into updater.exe. Without a key it refuses every update (UF-08).
set "UPDATE_KEY="
if exist "update_public_key.xml" set "UPDATE_KEY=/resource:update_public_key.xml,update_public_key.xml"
if not defined UPDATE_KEY echo [WARNING] update_public_key.xml is missing. This updater.exe will refuse every update.
"%CSC_EXE%" /nologo /target:winexe /platform:x64 /optimize+ /win32manifest:app.manifest /win32icon:frontend\public\favicon.ico /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll %UPDATE_KEY% /out:"updater.exe" updater.cs
if errorlevel 1 (
    echo [ERROR] Compilation of the updater failed.
    exit /b 1
)
echo updater.exe built successfully.

echo These files are not signed. Signing belongs to a production build, see "Windows code signing" in SECURITY.md.

endlocal
