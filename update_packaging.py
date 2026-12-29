# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Makes signed update packages for updater.exe (UF-08). updater.cs describes and checks the format.

  python update_packaging.py keygen E:\\safe-place\\urban-flow-update.key     once, by the owner of the releases
  python update_packaging.py build UrbanFlow-Update.zip [--production]

keygen makes a private key OUTSIDE the project and writes update_public_key.xml into the project. The public key is not
secret. It is built into updater.exe, so an installation accepts updates of this key only.

The private key comes from URBAN_FLOW_UPDATE_KEY_FILE (path) or URBAN_FLOW_UPDATE_KEY (content). It is never printed.
--production also signs the programs in the package for Windows (UF-07).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import release_packaging
import windows_signing

ROOT_DIR = Path(__file__).resolve().parent
PUBLIC_KEY = "update_public_key.xml"
VERSION_FILE = "frontend/package.json"
MANIFEST, SIGNATURE, PAYLOAD = "update-manifest.txt", "update-manifest.sig", "update-payload.zip"
KEY_BITS = 3072
VERSION = re.compile(r"(0|[1-9]\d{0,4})(\.(0|[1-9]\d{0,4})){2}")


class UpdateError(Exception):
    """No package was made. The message never contains the key."""


def updatable(rel: str) -> bool:
    """False for approved files that an update leaves alone. IsAllowedPath() in updater.cs is the rule that counts."""
    if rel.startswith(("backend/python/", "backend/uploads/", "backend/reports/")):
        return False
    return not any(part.startswith(".") for part in rel.split("/")) and "." in rel.rpartition("/")[2] and not rel.endswith("/_headers")


def _run(script: str, **env: str) -> str:
    try:
        return windows_signing._powershell(script, **env)
    except windows_signing.SigningError:
        raise UpdateError("The key could not be used. Check the key file and update_public_key.xml.") from None


# ---- keys ----------------------------------------------------------------------------------------------------------
def keygen(key_file: Path, root: Path = ROOT_DIR) -> None:
    key_file = Path(key_file).absolute()
    public_file = root / PUBLIC_KEY
    if key_file.resolve().is_relative_to(root.resolve()):
        raise UpdateError("The private key must be outside the project folder")
    if key_file.suffix.lower() != ".key":
        raise UpdateError("The name of the key file must end with .key")
    if key_file.exists() or public_file.exists():
        raise UpdateError(f"{key_file.name if key_file.exists() else PUBLIC_KEY} already exists. A new key makes updates for existing "
                          "installations impossible, so nothing was changed. Delete it yourself if that is what you want.")
    if not key_file.parent.is_dir():
        raise UpdateError("The folder for the key file does not exist")
    key_file.touch()
    # Only the current user may read it. This happens before the key is written.
    allowed = subprocess.run(["icacls", str(key_file), "/inheritance:r", "/grant:r", f"{os.environ['USERNAME']}:F", "/remove:g", "*S-1-5-18", "*S-1-5-32-544", "*S-1-3-4"], capture_output=True)
    if allowed.returncode != 0:
        key_file.unlink()
        raise UpdateError("The key file could not be protected, so no key was made")
    public = _run(f"""
$rsa = New-Object Security.Cryptography.RSACryptoServiceProvider {KEY_BITS}
$rsa.PersistKeyInCsp = $false
[IO.File]::WriteAllText($env:UF_FILE, $rsa.ToXmlString($true))
$rsa.ToXmlString($false)
""", UF_FILE=str(key_file)).strip()
    public_file.write_text(public + "\n", encoding="ascii")


def _private_key() -> str:
    key = os.environ.get("URBAN_FLOW_UPDATE_KEY", "").strip()
    if not key and (path := os.environ.get("URBAN_FLOW_UPDATE_KEY_FILE", "").strip()):
        if Path(path).resolve().is_relative_to(ROOT_DIR):
            raise UpdateError("The private key must be outside the project folder")
        try:
            key = Path(path).read_text(encoding="ascii").strip()
        except (OSError, ValueError):
            raise UpdateError("The file in URBAN_FLOW_UPDATE_KEY_FILE cannot be read") from None
    if not key:
        raise UpdateError("No key: set URBAN_FLOW_UPDATE_KEY_FILE or URBAN_FLOW_UPDATE_KEY. An unsigned update is never made.")
    return key


def sign(data: bytes, public_key: str) -> bytes:
    """RSA signature with SHA-256. Checked with the public key that is built into updater.exe before it is returned."""
    with tempfile.TemporaryDirectory(prefix="urbanflow-update-") as folder:
        source, target = Path(folder) / "data", Path(folder) / "signature"
        source.write_bytes(data)
        _run(f"""
$data = [IO.File]::ReadAllBytes($env:UF_DATA)
$rsa = New-Object Security.Cryptography.RSACryptoServiceProvider; $rsa.PersistKeyInCsp = $false
$rsa.FromXmlString($env:UF_KEY)
if ($rsa.PublicOnly) {{ exit 4 }}
$signature = $rsa.SignData($data, 'SHA256')
$check = New-Object Security.Cryptography.RSACryptoServiceProvider; $check.PersistKeyInCsp = $false
$check.FromXmlString($env:UF_PUBLIC)
if ($check.KeySize -lt {KEY_BITS} -or -not $check.VerifyData($data, 'SHA256', $signature)) {{ exit 5 }}
[IO.File]::WriteAllBytes($env:UF_SIGNATURE, $signature)
""", UF_KEY=_private_key(), UF_PUBLIC=public_key, UF_DATA=str(source), UF_SIGNATURE=str(target))
        return target.read_bytes()


# ---- packages ------------------------------------------------------------------------------------------------------
def manifest_of(payload: Path, version: str) -> bytes:
    if not VERSION.fullmatch(version):
        raise UpdateError("The version in frontend/package.json must look like 1.2.3")
    with payload.open("rb") as stream:
        lines = ["urban-flow-update 1", f"version {version}",
                 f"payload {hashlib.file_digest(stream, 'sha256').hexdigest()} {payload.stat().st_size}"]
    with zipfile.ZipFile(payload) as archive:
        for info in archive.infolist():
            with archive.open(info) as stream:
                lines.append(f"file {hashlib.file_digest(stream, 'sha256').hexdigest()} {info.file_size} {info.filename}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def pack(payload: Path, version: str, output: Path, public_key: str) -> None:
    """Sign a finished payload and write the package. An existing package stays as it is if something goes wrong."""
    manifest = manifest_of(payload, version)
    signature = sign(manifest, public_key)
    partial = output.with_name(output.name + ".partial")
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_STORED) as package:
            package.writestr(MANIFEST, manifest)
            package.writestr(SIGNATURE, signature)
            package.write(payload, PAYLOAD)
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)


def build(output: Path, root: Path = ROOT_DIR, production: bool = False) -> str:
    settings = windows_signing.load_settings() if production else None
    try:
        public_key = (root / PUBLIC_KEY).read_text(encoding="ascii")
    except OSError:
        raise UpdateError(f"{PUBLIC_KEY} is missing. Run keygen first.") from None
    _private_key()  # stops here if there is none, before the long work
    version = json.loads((root / VERSION_FILE).read_text(encoding="utf-8"))["version"]
    files, origin = release_packaging.select_release(root, strict=production)
    files = {rel: path for rel, path in files.items() if updatable(rel)}
    with tempfile.TemporaryDirectory(prefix="urbanflow-update-") as folder:
        if settings:
            windows_signing.sign_copies(files, origin, Path(folder), settings)
        payload = Path(folder) / PAYLOAD
        release_packaging.build_archive(payload, files, {rel: origin[rel] for rel in files})  # searches for secrets (UF-04)
        records = windows_signing.verify([payload], settings.publisher) if settings else None
        pack(payload, version, output, public_key)
    windows_signing.write_report(output, records)
    return version


def main() -> int:
    parser = argparse.ArgumentParser(description="Signed update packages of Urban Flow")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("keygen").add_argument("key_file", type=Path)
    make = commands.add_parser("build")
    make.add_argument("output", type=Path)
    make.add_argument("--production", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "keygen":
            keygen(args.key_file)
            print(f"Private key: {args.key_file}\nKeep it secret and keep a copy in a second safe place. Without it, no more updates are possible.\n"
                  f"Public key: {PUBLIC_KEY}. Build updater.exe and the installer again, so that they contain it.")
        else:
            version = build(args.output, production=args.production)
            print(f"SUCCESS: {args.output.name} updates Urban Flow to version {version}")
    except (UpdateError, release_packaging.ReleaseBlocked, windows_signing.SigningError) as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
