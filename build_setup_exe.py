# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import release_packaging
import windows_signing

WORK_DIR = Path(__file__).resolve().parent

# Check for installation in LocalAppData or fallback to WORK_DIR
LOCALAPPDATA = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
candidate_source = Path(LOCALAPPDATA) / "Programs" / "Urban Flow"
SOURCE_DIR = candidate_source if candidate_source.is_dir() else WORK_DIR

# Determine output directory (Desktop or current work dir)
desktop_candidate = Path(os.getenv("USERPROFILE", str(Path.home()))) / "Desktop"
onedrive_desktop = Path(os.getenv("USERPROFILE", str(Path.home()))) / "OneDrive" / "Desktop"
if onedrive_desktop.is_dir():
    DESKTOP = onedrive_desktop
elif desktop_candidate.is_dir():
    DESKTOP = desktop_candidate
else:
    DESKTOP = WORK_DIR

OUT_EXE = DESKTOP / "Urban Flow Setup.exe"

# 64-bit / 32-bit CSC compiler resolution
CSC_EXE = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
if not CSC_EXE.is_file():
    CSC_EXE = Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe")

for arg in sys.argv[1:]:
    if arg.startswith("--source="):
        SOURCE_DIR = Path(arg.split("=", 1)[1])
    elif arg.startswith("--out="):
        OUT_EXE = Path(arg.split("=", 1)[1])

def is_excluded(rel_str: str) -> bool:
    """True if the file does not belong in a release. The rules are in release_packaging.py (UF-04)."""
    return not release_packaging.approved(rel_str.replace("\\", "/"))


def build_payload(payload_zip: Path, work_dir: Path, source_dir: Path, strict: bool = False, signing=None) -> None:
    """The only function that makes the release payload. Raises ReleaseBlocked and leaves no payload with a finding."""
    files, origin = release_packaging.select_release(work_dir, source_dir, strict=strict)
    with tempfile.TemporaryDirectory(prefix="urbanflow-signing-") as folder:
        if signing:
            windows_signing.sign_copies(files, origin, Path(folder), signing)
        release_packaging.build_archive(payload_zip, files, origin)


def installer_source(setup_cs: Path, payload_zip: Path) -> str:
    """The source of the installer with the checksum of its payload. The installer refuses any other payload (UF-16)."""
    source, empty = setup_cs.read_text(encoding="utf-8"), 'ExpectedPayloadSha256 = ""'
    if source.count(empty) != 1:
        sys.exit("setup_form.cs has no place for the checksum. No installer was built.")
    with payload_zip.open("rb") as payload:
        return source.replace(empty, f'ExpectedPayloadSha256 = "{hashlib.file_digest(payload, "sha256").hexdigest()}"')


def main():
    """Development build by default. With --production every file of ours is signed and checked, or nothing is released."""
    production = "--production" in sys.argv
    signing = windows_signing.load_settings() if production else None  # stops here if signing is not possible
    payload_zip = WORK_DIR / "urban_flow_payload.zip"
    has_source_override = any(arg.startswith("--source=") for arg in sys.argv[1:])
    rebuild_zip = production or "--rebuild-zip" in sys.argv or has_source_override or not payload_zip.exists() or payload_zip.stat().st_size < 100 * 1024 * 1024

    if rebuild_zip:
        print("=== [1/3] Building Complete Urban Flow payload ZIP ===")
        build_payload(payload_zip, WORK_DIR, SOURCE_DIR, strict=production or "--strict" in sys.argv, signing=signing)
    else:
        print(f"Checking existing payload ZIP: {payload_zip.name} ({payload_zip.stat().st_size / (1024 * 1024):.1f} MB)")
        release_packaging.verify_archive(payload_zip)
    records = windows_signing.verify([payload_zip], signing.publisher) if signing else []

    print(f"=== [2/3] Compiling {OUT_EXE.name} with csc.exe ===")
    setup_cs = WORK_DIR / "setup_form.cs"
    icon_ico = WORK_DIR / "frontend/public/favicon.ico"
    manifest = WORK_DIR / "app.manifest"
    emblem = WORK_DIR / "frontend/public/urban-flow-dark.png"

    # Compiled in a temporary folder: a file that could not be signed never gets the place of a release
    with tempfile.TemporaryDirectory(prefix="urbanflow-setup-") as folder:
        local_out = Path(folder).resolve() / "Urban Flow Setup.exe"
        cmd = [
            str(CSC_EXE),
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            f"/out:{local_out}",
            f"/win32icon:{icon_ico}",
            f"/win32manifest:{manifest}",
            "/reference:System.IO.Compression.dll",
            "/reference:System.IO.Compression.FileSystem.dll",
            f"/resource:{payload_zip},urban_flow_payload.zip",
        ]
        if emblem.is_file():
            cmd.append(f"/resource:{emblem},urban_flow_emblem.png")
        source = Path(folder).resolve() / "setup_form.cs"
        source.write_text(installer_source(setup_cs, payload_zip), encoding="utf-8-sig")
        cmd.append(str(source))

        print("Running 64-bit C# compilation...")
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print("Compilation STDERR:\n", res.stderr)
            print("Compilation STDOUT:\n", res.stdout)
            sys.exit(res.returncode)

        print("=== [3/3] Signing the installer ===" if signing else "=== [3/3] Signing skipped, development build ===")
        if signing:
            windows_signing.sign([local_out], signing)
            records = windows_signing.verify([local_out], signing.publisher) + records
        shutil.copy2(local_out, OUT_EXE)
    windows_signing.write_report(OUT_EXE, records)
    print(f"SUCCESS: {OUT_EXE} compiled cleanly! ({OUT_EXE.stat().st_size / (1024 * 1024):.1f} MB)")

    if "--clean" in sys.argv and payload_zip.is_file():
        try:
            payload_zip.unlink()
            print("Temporary payload ZIP removed.")
        except Exception:
            pass

if __name__ == "__main__":
    try:
        main()
    except (release_packaging.ReleaseBlocked, windows_signing.SigningError) as blocked:
        sys.exit(f"{blocked}\nNo installer was built.")
