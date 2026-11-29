# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Harsh Aggarwal <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Harsh Aggarwal
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Harsh Aggarwal.

# Urban Flow - Build Standalone ZIP Package
import subprocess
import sys
import zipfile
from pathlib import Path

WORK_DIR = Path(__file__).resolve().parent
PAYLOAD_ZIP = WORK_DIR / "urban_flow_payload.zip"
APP_DIR = Path(r"C:\Users\HARSH AGGARWAL\AppData\Local\Programs\Urban Flow")
OUT_ZIP = Path(r"C:\Users\HARSH AGGARWAL\OneDrive\Desktop\Urban-Flow-v1.0-Standalone.zip")

print("Ensuring binaries are unblocked before standalone packaging...")
safe_work = str(WORK_DIR).replace("'", "''")
sign_script = f"""
$targets = @(
    '{safe_work}\\backend\\python\\python.exe',
    '{safe_work}\\backend\\python\\pythonw.exe',
    '{safe_work}\\Urban Flow.exe',
    '{safe_work}\\updater.exe'
)
foreach ($t in $targets) {{
    if (Test-Path $t) {{
        Unblock-File -Path $t -ErrorAction SilentlyContinue
    }}
}}
$now = Get-Date
$cert = Get-ChildItem Cert:\\CurrentUser\\My -CodeSigningCert | Where-Object {{
    $_.HasPrivateKey -and ($_.Issuer -ne $_.Subject) -and ($_.NotAfter -gt $now) -and ($_.NotBefore -le $now)
}} | Select-Object -First 1
if ($cert) {{
    $customTargets = @(
        '{safe_work}\\Urban Flow.exe',
        '{safe_work}\\updater.exe'
    )
    foreach ($t in $customTargets) {{
        if (Test-Path $t) {{
            $sig = Set-AuthenticodeSignature -FilePath $t -Certificate $cert
            if ($sig.Status -ne 'Valid') {{
                Write-Warning "Signature status for $($t): $($sig.StatusMessage)"
            }}
        }}
    }}
}}
"""
res = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", sign_script], capture_output=True, text=True)
if res.stdout and res.stdout.strip():
    print(res.stdout.strip())
if res.stderr and res.stderr.strip():
    print(res.stderr.strip(), file=sys.stderr)
if res.returncode != 0:
    print(f"Warning: Standalone pre-packaging signing script exited with code {res.returncode}", file=sys.stderr)

print("Reading source payload...")
if not PAYLOAD_ZIP.is_file():
    print(f"Error: {PAYLOAD_ZIP} not found.")
    sys.exit(1)

override_names = {
    "Run Urban Flow.bat",
    "Create Desktop Shortcut.bat",
    "README.txt",
    "Urban Flow.vbs",
    "Urban Flow.bat",
    "Urban Flow.exe",
    "launch_app.py",
    "Launch Urban Flow (Web Mode).bat",
    "Urban Flow (Web Mode).vbs",
    "run_web.py",
    "frontend/electron/main.cjs",
    "setup_form.cs"
}

TMP_ZIP = OUT_ZIP.with_suffix('.tmp')
if TMP_ZIP.exists():
    try: TMP_ZIP.unlink()
    except Exception: pass

with zipfile.ZipFile(PAYLOAD_ZIP, "r") as in_zf, zipfile.ZipFile(TMP_ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as out_zf:
    total = len(in_zf.infolist())
    for i, info in enumerate(in_zf.infolist()):
        if info.filename in override_names:
            continue
        arcname = "Urban-Flow/" + info.filename
        content = in_zf.read(info.filename)
        out_zf.writestr(arcname, content)
        if (i + 1) % 2500 == 0 or (i + 1) == total:
            print(f"Packaged {i + 1}/{total} files...")

    # Ensure top-level launcher batch, vbs, and python files are in Urban-Flow root
    root_files = [
        "Run Urban Flow.bat",
        "Create Desktop Shortcut.bat",
        "README.txt",
        "Urban Flow.vbs",
        "Urban Flow.bat",
        "Urban Flow.exe",
        "launch_app.py",
        "Launch Urban Flow (Web Mode).bat",
        "Urban Flow (Web Mode).vbs",
        "run_web.py"
    ]
    for fname in root_files:
        fpath = WORK_DIR / fname if (WORK_DIR / fname).is_file() else (APP_DIR / fname)
        if fpath.is_file():
            out_zf.write(fpath, arcname=f"Urban-Flow/{fname}")
            print(f"Added {fname}")

    # Ensure latest internal modules are also updated
    for internal_path in ["frontend/electron/main.cjs", "setup_form.cs"]:
        fpath = WORK_DIR / internal_path if (WORK_DIR / internal_path).is_file() else (APP_DIR / internal_path)
        if fpath.is_file():
            out_zf.write(fpath, arcname=f"Urban-Flow/{internal_path}")
            print(f"Added latest {internal_path}")

if OUT_ZIP.exists():
    try: OUT_ZIP.unlink()
    except Exception: pass
TMP_ZIP.replace(OUT_ZIP)

size_mb = OUT_ZIP.stat().st_size / (1024 * 1024)
print(f"SUCCESS: Created {OUT_ZIP.name} ({size_mb:.1f} MB)")
