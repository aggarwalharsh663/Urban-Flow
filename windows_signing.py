# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Authenticode signing of Windows releases, and the check that a release really is signed (UF-07).

  DEVELOPMENT build (default)   needs no certificate, signs nothing, and says so.
  PRODUCTION build (--production)   signs with SHA-256 and a trusted timestamp, then checks every signature again.
                                    Any doubt raises SigningError and no release is made.

Only files that Urban Flow itself compiles are signed (OWN_BINARIES and the installer). Files of other publishers keep
their own signature. This module never removes the Mark-of-the-Web and never changes a Windows protection.

Settings come from environment variables only. See "Windows code signing" in SECURITY.md.

  URBAN_FLOW_SIGN_PUBLISHER      name in the certificate (CN). Every signature must come from exactly this publisher.
  URBAN_FLOW_SIGN_THUMBPRINT     certificate in the Windows store: USB token or a cloud key provider. Preferred.
  URBAN_FLOW_SIGN_PFX_BASE64     or a certificate file, base64 encoded,
  URBAN_FLOW_SIGN_PFX_PASSWORD      with its password.
  URBAN_FLOW_SIGN_TIMESTAMP_URL  optional, another RFC 3161 timestamp service
  URBAN_FLOW_SIGNTOOL            optional, path of signtool.exe

  python windows_signing.py preflight                        are all settings for a production build there?
  python windows_signing.py verify FILE... [--prefix P]      check .exe files and release archives (.zip)
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Optional

OWN_BINARIES = ("Urban Flow.exe", "updater.exe")  # in every production package, next to the installer itself
BINARY_SUFFIXES = (".exe", ".dll", ".pyd", ".node", ".msi")
TIMESTAMP_URL = "http://timestamp.digicert.com"  # RFC 3161. The answer is signed, so http is the normal way.
PFX_SETTINGS = ("URBAN_FLOW_SIGN_PFX_BASE64", "URBAN_FLOW_SIGN_PFX_PASSWORD")


class SigningError(Exception):
    """A production release must not be made. The message never contains a credential."""


@dataclass(frozen=True)
class Settings:
    publisher: str
    signtool: Path
    timestamp_url: str
    thumbprint: Optional[str]  # None: the certificate comes from the PFX settings


# ---- settings ------------------------------------------------------------------------------------------------------
def find_signtool(env: Mapping[str, str] = os.environ) -> Optional[Path]:
    if chosen := env.get("URBAN_FLOW_SIGNTOOL", "").strip():
        return Path(chosen) if Path(chosen).is_file() else None
    kits = Path(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    found = sorted(kits.glob("10.*/x64/signtool.exe"), key=lambda p: [int(n) for n in re.findall(r"\d+", p.parts[-3])])
    if found:
        return found[-1]
    on_path = shutil.which("signtool.exe")
    return Path(on_path) if on_path else None


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    """The settings of a production build. Raises SigningError that names everything that is missing."""
    problems = []
    if sys.platform != "win32":
        problems.append("signing needs Windows")
    publisher = env.get("URBAN_FLOW_SIGN_PUBLISHER", "").strip()
    if not publisher:
        problems.append("URBAN_FLOW_SIGN_PUBLISHER is not set (the name in the certificate)")
    thumbprint = re.sub(r"\s", "", env.get("URBAN_FLOW_SIGN_THUMBPRINT", "")).upper()
    has_pfx = [bool(env.get(name, "").strip()) for name in PFX_SETTINGS]
    if thumbprint and any(has_pfx):
        problems.append("set either URBAN_FLOW_SIGN_THUMBPRINT or the two URBAN_FLOW_SIGN_PFX_ settings, not both")
    elif thumbprint and not re.fullmatch(r"[0-9A-F]{40}", thumbprint):
        problems.append("URBAN_FLOW_SIGN_THUMBPRINT must have 40 hexadecimal characters")
    elif not thumbprint and not all(has_pfx):
        problems.append("no certificate: set URBAN_FLOW_SIGN_THUMBPRINT, or " + " and ".join(PFX_SETTINGS))
    timestamp_url = env.get("URBAN_FLOW_SIGN_TIMESTAMP_URL", "").strip() or TIMESTAMP_URL
    if not re.fullmatch(r"https?://[^\s@]+", timestamp_url):
        problems.append("URBAN_FLOW_SIGN_TIMESTAMP_URL must be an http or https address without a login")
    signtool = find_signtool(env)
    if signtool is None:
        problems.append("signtool.exe was not found. Install the Windows SDK or set URBAN_FLOW_SIGNTOOL")
    if problems:
        raise SigningError("A production build cannot be signed:\n  - " + "\n  - ".join(problems))
    return Settings(publisher, signtool, timestamp_url, thumbprint or None)


# ---- Windows tools -------------------------------------------------------------------------------------------------
def _tool_env(**extra: str) -> dict[str, str]:
    """No certificate data for programs that do not need it. PSModulePath of PowerShell 7 breaks Windows PowerShell."""
    hidden = {*PFX_SETTINGS, "PSMODULEPATH", "URBAN_FLOW_UPDATE_KEY"}
    return {**{k: v for k, v in os.environ.items() if k.upper() not in hidden}, **extra}


def _powershell(script: str, **env: str) -> str:
    if sys.platform != "win32":
        raise SigningError("Windows signatures can only be checked on Windows")
    program = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    prelude = "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
    result = subprocess.run([str(program), "-NoProfile", "-NonInteractive", "-Command", prelude + script],
                            capture_output=True, encoding="utf-8", errors="replace", env=_tool_env(**env))
    if result.returncode != 0:
        # The error text of Windows is not shown: it could repeat a value
        raise SigningError(f"PowerShell stopped with exit code {result.returncode}")
    return result.stdout


# A certificate that was already in the store is left there afterwards.
_IMPORT = """
$bytes = [Convert]::FromBase64String($env:UF_PFX)
$flags = [Security.Cryptography.X509Certificates.X509KeyStorageFlags]'UserKeySet,PersistKeySet'
$cert = New-Object Security.Cryptography.X509Certificates.X509Certificate2 -ArgumentList $bytes, $env:UF_PASSWORD, $flags
if (-not $cert.HasPrivateKey) { exit 3 }
$known = Test-Path "Cert:\\CurrentUser\\My\\$($cert.Thumbprint)"
if (-not $known) {
    $store = New-Object Security.Cryptography.X509Certificates.X509Store 'My','CurrentUser'
    $store.Open('ReadWrite'); $store.Add($cert); $store.Close()
}
"$($cert.Thumbprint) $known"
"""


@contextlib.contextmanager
def _certificate(settings: Settings) -> Iterator[str]:
    """The thumbprint to sign with. A certificate from the PFX settings is in the store only while it is needed.
    So its password is never on a command line, where other programs could read it."""
    if settings.thumbprint:
        yield settings.thumbprint
        return
    try:
        answer = _powershell(_IMPORT, UF_PFX=os.environ[PFX_SETTINGS[0]], UF_PASSWORD=os.environ[PFX_SETTINGS[1]])
        thumbprint, known = answer.split()
    except (SigningError, ValueError):
        raise SigningError("The certificate of the PFX settings could not be opened. Check the file and its password.") from None
    try:
        yield thumbprint
    finally:
        if known != "True":
            _powershell('Remove-Item "Cert:\\CurrentUser\\My\\$env:UF_THUMBPRINT" -DeleteKey', UF_THUMBPRINT=thumbprint)


def sign(paths: Iterable[Path], settings: Settings) -> None:
    """Sign the files, then check them. Raises SigningError if one of them is not signed as it must be."""
    paths = [Path(p) for p in paths]
    with _certificate(settings) as thumbprint:
        result = subprocess.run(
            [str(settings.signtool), "sign", "/sha1", thumbprint, "/fd", "SHA256", "/tr", settings.timestamp_url,
             "/td", "SHA256", "/d", "Urban Flow", *map(str, paths)],
            capture_output=True, text=True, errors="replace", env=_tool_env())
    # 2 means "signed, but with a warning", for example without a timestamp. That is not good enough here.
    if result.returncode != 0:
        raise SigningError(f"signtool could not sign (exit code {result.returncode}):\n{(result.stderr or result.stdout).strip()}")
    problems = [p for path in paths for p in own_problems(path.name, inspect([path])[0], settings.publisher, settings.signtool)]
    if problems:
        raise SigningError("The new signature is not acceptable:\n  - " + "\n  - ".join(problems))


def sign_copies(files: dict[str, Path], origin: dict[str, Path], folder: Path, settings: Settings) -> None:
    """Replace our programs in a list of release files by signed copies in `folder`. The originals stay as they are."""
    folder = Path(folder).resolve()
    missing = [name for name in OWN_BINARIES if name not in files]
    if missing:
        raise SigningError(f"Expected files are missing: {', '.join(missing)}. Compile them first.")
    for name in OWN_BINARIES:
        shutil.copyfile(files[name], folder / name)
        files[name], origin[name] = folder / name, folder
    sign([files[name] for name in OWN_BINARIES], settings)


# ---- checking ------------------------------------------------------------------------------------------------------
# AuthRoot holds the public certificate authorities that Microsoft delivers. A home-made certificate that somebody
# marked as trusted on the build computer is not in it, although Windows then calls the signature "Valid".
_INSPECT = """
$out = foreach ($path in [IO.File]::ReadAllLines($env:UF_LIST)) {
    $s = Get-AuthenticodeSignature -LiteralPath $path
    $c = $s.SignerCertificate; $name = ''; $thumb = ''; $public = $false
    if ($c) {
        $name = $c.GetNameInfo('SimpleName', $false); $thumb = $c.Thumbprint
        $chain = New-Object Security.Cryptography.X509Certificates.X509Chain
        $chain.ChainPolicy.RevocationMode = 'NoCheck'
        [void]$chain.Build($c)
        $root = $chain.ChainElements[$chain.ChainElements.Count - 1].Certificate
        $public = ($chain.ChainElements.Count -gt 1) -and (Test-Path "Cert:\\LocalMachine\\AuthRoot\\$($root.Thumbprint)")
    }
    @{ path = $path; status = "$($s.Status)"; signer = $name; thumbprint = $thumb; public_ca = $public
       timestamped = [bool]$s.TimeStamperCertificate } | ConvertTo-Json -Compress
}
$out
"""


def inspect(paths: Iterable[Path]) -> list[dict]:
    """What Windows says about each file: status, signer, thumbprint, public_ca, timestamped."""
    paths = [str(Path(p).resolve(strict=True)) for p in paths]
    if not paths:
        return []
    with tempfile.TemporaryDirectory(prefix="urbanflow-signing-") as folder:
        listing = Path(folder) / "files.txt"
        listing.write_text("\n".join(paths), encoding="utf-8")
        found = [json.loads(line) for line in _powershell(_INSPECT, UF_LIST=str(listing)).splitlines() if line.strip()]
    if [f["path"] for f in found] != paths:
        raise SigningError("Windows did not report on every file")
    return found


def own_problems(name: str, found: dict, publisher: str, signtool: Optional[Path]) -> list[str]:
    """Why this file of ours may not be in a production release. An empty list means that it is properly signed."""
    if found["status"] == "NotSigned":
        return [f"{name}: not signed"]
    if found["status"] != "Valid":
        return [f"{name}: signature not valid ({found['status']})"]
    problems = []
    if not found["public_ca"]:
        problems.append(f"{name}: the certificate does not come from a public certificate authority")
    if found["signer"] != publisher:
        problems.append(f"{name}: signed by \"{found['signer']}\", expected \"{publisher}\"")
    if not found["timestamped"]:
        problems.append(f"{name}: no trusted timestamp, the signature would end with the certificate")
    if signtool is None:
        return problems + [f"{name}: signtool.exe is needed to check the signature, but it was not found"]
    second = subprocess.run([str(signtool), "verify", "/pa", "/all", "/tw", "/v", found["path"]],
                            capture_output=True, text=True, errors="replace", env=_tool_env())
    hashes = re.findall(r"Hash of file \((\w+)\)", second.stdout)
    if second.returncode != 0:
        problems.append(f"{name}: signtool verify failed (exit code {second.returncode})")
    elif not hashes or any(h.lower() != "sha256" for h in hashes):
        problems.append(f"{name}: the signature does not use SHA-256")
    return problems


def verify(paths: Iterable[Path], publisher: str, prefix: str = "", signtool: Optional[Path] = None) -> list[dict]:
    """
    Check finished production files. A .zip must contain all OWN_BINARIES, properly signed. Files of other publishers in
    it may be unsigned, which is reported, but a broken or home-made signature is refused.
    Returns one record for each file of ours. Raises SigningError.
    """
    if not publisher:
        raise SigningError("URBAN_FLOW_SIGN_PUBLISHER is not set, so the publisher cannot be checked")
    signtool = signtool or find_signtool()
    problems: list[str] = []
    records: list[dict] = []

    def own(name: str, path: Path, found: dict) -> None:
        problems.extend(own_problems(name, found, publisher, signtool))
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        records.append({"file": name, "sha256": sha, **{k: v for k, v in found.items() if k != "path"}})

    for path in map(Path, paths):
        if not path.is_file():
            problems.append(f"{path.name}: expected file is missing")
        elif path.suffix.lower() != ".zip":
            own(path.name, path, inspect([path])[0])
        else:
            with tempfile.TemporaryDirectory(prefix="urbanflow-signing-") as folder, zipfile.ZipFile(path) as archive:
                # Numbered names: nothing from the archive decides where a file is written
                members = [n for n in archive.namelist() if n.lower().endswith(BINARY_SUFFIXES)]
                copies = {}
                for number, member in enumerate(members):
                    copies[member] = Path(folder) / f"{number}{Path(member).suffix}"
                    with archive.open(member) as source, copies[member].open("wb") as target:
                        shutil.copyfileobj(source, target)
                found = dict(zip(members, inspect(copies.values())))
                for name in OWN_BINARIES:
                    if prefix + name in found:
                        own(f"{path.name}/{name}", copies[prefix + name], found[prefix + name])
                    else:
                        problems.append(f"{path.name}/{name}: expected file is missing")
                others = {n: f for n, f in found.items() if n not in {prefix + o for o in OWN_BINARIES}}
                problems += [f"{path.name}/{n}: file of another publisher with a bad signature ({f['status']}, \"{f['signer']}\")"
                             for n, f in others.items() if f["status"] not in ("Valid", "NotSigned")]
                if unsigned := sum(f["status"] == "NotSigned" for f in others.values()):
                    print(f"NOTE: {path.name} contains {unsigned} unsigned files of other publishers. "
                          "Smart App Control may block them. They are not signed in the name of Urban Flow.")
    if problems:
        shown = problems[:40] + ([f"and {len(problems) - 40} more"] if len(problems) > 40 else [])
        raise SigningError("This is not a signed production release:\n  - " + "\n  - ".join(shown))
    if not records:
        raise SigningError("There was nothing to check")
    for record in records:
        print(f"Signature valid: {record['file']} ({record['signer']}, timestamped)")
    return records


# ---- report --------------------------------------------------------------------------------------------------------
def report_path(output: Path) -> Path:
    return Path(output).with_name(Path(output).stem + ".signing.json")


def write_report(output: Path, records: Optional[list[dict]]) -> None:
    """Written next to each result. records is what verify() returned, None for a development build."""
    signed = bool(records)
    if not signed:
        print(f"DEVELOPMENT BUILD, NOT SIGNED: {Path(output).name}. Do not give it to customers.")
    report_path(output).write_text(json.dumps(
        {"build": "production" if signed else "development", "signed": signed, "files": records or []}, indent=1), encoding="utf-8")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Windows code signing of Urban Flow")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("preflight")
    check = commands.add_parser("verify")
    check.add_argument("files", nargs="+", type=Path)
    check.add_argument("--prefix", default="", help="folder in the .zip files, for example Urban-Flow/")
    args = parser.parse_args(argv)
    try:
        if args.command == "preflight":
            settings = load_settings()
            print(f"Settings for signing are complete. Publisher: {settings.publisher}. The certificate itself was not tested.")
        else:
            verify(args.files, os.environ.get("URBAN_FLOW_SIGN_PUBLISHER", "").strip(), args.prefix)
    except SigningError as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
