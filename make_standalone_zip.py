# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

# Urban Flow - Build Standalone ZIP Package from the checked payload of build_setup_exe.py
import argparse
import os
import sys
import tempfile
import zipfile
from pathlib import Path

import release_packaging
import windows_signing

WORK_DIR = Path(__file__).resolve().parent
PREFIX = "Urban-Flow/"
# These come from the project folder again, in case they changed after the payload was built
LATEST = (
    "Run Urban Flow.bat", "Create Desktop Shortcut.bat", "README.txt", "Urban Flow.vbs", "Urban Flow.bat",
    "Urban Flow.exe", "launch_app.py", "setup_form.cs",
)


def default_output() -> Path:
    for folder in (Path.home() / "OneDrive" / "Desktop", Path.home() / "Desktop"):
        if folder.is_dir():
            return folder / "Urban-Flow-v1.0-Standalone.zip"
    return WORK_DIR / "Urban-Flow-v1.0-Standalone.zip"


def build(payload: Path, output: Path, work_dir: Path = WORK_DIR, production: bool = False) -> None:
    """Unpack the checked payload to a temporary folder and package it again below Urban-Flow/.
    production: the programs stay the signed ones of the payload, those of the project folder are not signed."""
    current = release_packaging.collect(work_dir)
    if current.problems:
        raise release_packaging.ReleaseBlocked(current.problems)
    release_packaging.verify_archive(payload)
    with tempfile.TemporaryDirectory(prefix="urbanflow-release-") as folder:
        unpacked = Path(folder).resolve()
        with zipfile.ZipFile(payload) as archive:
            archive.extractall(unpacked)
        files, origin = {}, {}
        for path in unpacked.rglob("*"):
            rel = path.relative_to(unpacked).as_posix()
            if path.is_file() and rel != release_packaging.MANIFEST_NAME:
                files[rel], origin[rel] = path, unpacked
        for rel, path in current.files.items():
            if production and rel in windows_signing.OWN_BINARIES:
                continue
            # main.cjs needs the other files of its folder, so all of them are replaced together
            if rel in LATEST or rel.startswith("frontend/electron/"):
                files[rel], origin[rel] = path, Path(work_dir).resolve()
        release_packaging.build_archive(output, files, origin, prefix=PREFIX)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the standalone ZIP of Urban Flow")
    parser.add_argument("--payload", type=Path, default=WORK_DIR / "urban_flow_payload.zip")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--production", action="store_true", help="signed release, needs a payload made with --production")
    args = parser.parse_args()
    if not args.payload.is_file():
        sys.exit(f"Error: {args.payload.name} not found. Run build_setup_exe.py --rebuild-zip first.")
    output = args.out or default_output()
    records = []
    try:
        if args.production:
            publisher = os.environ.get("URBAN_FLOW_SIGN_PUBLISHER", "").strip()  # nothing is signed here, only checked
            windows_signing.verify([args.payload], publisher)
        build(args.payload, output, production=args.production)
        if args.production:
            try:
                records = windows_signing.verify([output], publisher, PREFIX)
            except windows_signing.SigningError:
                output.unlink()
                raise
        windows_signing.write_report(output, records)
    except (release_packaging.ReleaseBlocked, windows_signing.SigningError) as blocked:
        sys.exit(f"{blocked}\nNo standalone ZIP was built.")
    print(f"SUCCESS: Created {output.name} ({output.stat().st_size / (1024 * 1024):.1f} MB)")


if __name__ == "__main__":
    main()
