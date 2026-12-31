# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Decides which files may leave this computer in a release (UF-04). Every release archive is made by build_archive().

  1. ALLOWLIST   A file is packaged only if a rule below names its place and type. Everything else stays out.
  2. NAMES       A credential file in an unexpected place stops the build, also when no rule would package it.
  3. LINKS       Links and junctions are refused, so nothing outside the folder can be reached.
  4. FINAL CHECK The finished archive is opened again. Its names, hashes and CONTENTS are checked. Only then does
                 it get its real name. Any finding deletes it and stops the build.
  5. MANIFEST    release-manifest.json in the archive lists every file with size and SHA-256.

Messages name the file and the kind of secret, never the secret.

  python release_packaging.py check [--strict]        check this folder without building (CI)
  python release_packaging.py verify ARCHIVE [--prefix Urban-Flow/]
  python release_packaging.py stage FOLDER            copy the approved files into a folder
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Callable, Iterable, Iterator, Optional
from urllib.parse import unquote

ROOT_DIR = Path(__file__).resolve().parent
MANIFEST_NAME = "release-manifest.json"
MANIFEST_FORMAT = 1


class ReleaseBlocked(Exception):
    """The release must not be built. `problems` holds one safe line per finding."""

    def __init__(self, problems: Iterable[str]):
        self.problems = sorted(set(problems))
        shown = self.problems[:40]
        more = len(self.problems) - len(shown)
        super().__init__(
            "Release blocked:\n  - " + "\n  - ".join(shown) + (f"\n  - and {more} more" if more else "")
        )


# ---- 1. allowlist ------------------------------------------------------------------------------------------------
# Single files. A path with a hidden part (.name) can only be approved here.
FILES = {
    "Apply-Update.bat", "Build Frontend.bat", "Copy To Desktop.bat", "Create Desktop Shortcut.bat",
    "Launch Urban Flow (Web Mode).bat", "Run Urban Flow.bat", "Start VIT Demo.bat", "Urban Flow.bat",
    "Urban Flow.vbs", "Urban Flow (Web Mode).vbs", "create-shortcut.bat", "start.bat", "start-local.ps1",
    "Urban Flow.exe", "updater.exe", "app.manifest",
    "launch_app.py", "run_web.py", "run_vit_demo.py", "release_packaging.py",
    "launcher.cs", "setup_form.cs", "updater.cs", "build-launcher.bat",
    "README.md", "README.txt", "README-WINDOWS-APP.md", "RELEASE_NOTES.md", "SECURITY.md", "VIT-DEMO.md",
    ".urban_flow/legal/CONTRIBUTING.md", ".urban_flow/legal/HarshAggarwal.cer", ".urban_flow/legal/LICENSE",
    ".urban_flow/legal/NOTICE", ".urban_flow/legal/verify_claim.py",
    "backend/.env.example", "backend/uploads/.gitkeep", "backend/reports/.gitkeep",
    "backend/camera_geometry.json", "backend/camera_geometry.example.json", "backend/geometry_sim.json",
    "backend/requirements.txt", "backend/requirements-api.txt", "backend/requirements.lock", "backend/setup.ps1",
    "backend/run-backend.bat", "backend/run-backend.ps1", "backend/run-backend-sim-trained.bat",
    "backend/run-backend-simulation-model.bat",
    "frontend/dist/client/_headers", "frontend/README.md", "frontend/run-frontend.bat", "frontend/package.json",
    "frontend/package-lock.json", "frontend/bun.lock", "frontend/bunfig.toml", "frontend/components.json",
    "frontend/tsconfig.json",
}

# Folder -> file types. Applies to all levels below the folder, except where "*" ends the pattern: that level only.
TREES = {
    "backend/*": {".py", ".pt"},
    "backend/services": {".py"},
    "backend/models": {".pt", ".torchscript"},
    "backend/simulation_model": {".pt", ".json"},
    "frontend/*": {".js", ".ts"},
    "frontend/dist/client": {".html", ".js", ".css", ".png", ".ico", ".svg", ".jpg", ".jpeg", ".webp", ".woff", ".woff2", ".txt", ".webmanifest"},
    "frontend/electron": {".cjs", ".html", ".png", ".ico"},
    "frontend/public": {".png", ".ico", ".svg", ".jpg", ".txt", ".webmanifest"},
    "frontend/src": {".ts", ".tsx", ".js", ".jsx", ".css", ".svg", ".png", ".md"},
    "simulator": {".py", ".js", ".css", ".html", ".json", ".csv", ".xml", ".sumocfg", ".sh", ".bat", ".md", ".txt", ".png", ".jpg", ".svg"},
    "vit_sim": {".js", ".css", ".html", ".json", ".jpg", ".jpeg", ".png", ".bin", ".xml", ".sumocfg", ".sh", ".bat", ".py", ".md", ".txt", ".svg", ".webp", ".woff2"},
}

# The bundled Python and its packages. Its file types are too many to list, so names and contents decide.
RUNTIME = "backend/python"
RUNTIME_SKIP = ("backend/python/Lib/test/",)  # Python's own tests, they contain private test keys
RUNTIME_CA_FILES = {  # public root certificates, needed for HTTPS
    "backend/python/Lib/site-packages/certifi/cacert.pem",
    "backend/python/Lib/site-packages/pip/_vendor/certifi/cacert.pem",
}

# In allowed folders, but only for development
DEVELOPMENT_ONLY = (
    "simulator/tests/", "frontend/src/test/", "simulator/data/clips/", "frontend/eslint.config.js",
    "frontend/vitest.config.ts",
)
JUNK_SUFFIXES = {".pyc", ".pyo", ".log", ".tmp", ".bak", ".old", ".orig", ".swp"}

# A release without one of these does not start
REQUIRED = (
    "launch_app.py", "run_web.py", "backend/main.py", "backend/ipc_worker.py", "backend/security_config.py",
    "backend/services/detection.py", "backend/services/video_tracker.py", "backend/yolov8n.pt", "backend/urbanflow_india.pt",
    "backend/.env.example", "frontend/package.json", "frontend/dist/client/index.html", "frontend/electron/main.cjs",
    "frontend/electron/preload.cjs", "simulator/main/game.py", "simulator/web/index.html",
    "simulator/web/vendor/three.min.js", "vit_sim/index.html", "vit_sim/urbanflow_bridge.js",
    "vit_sim/vendor/three.min.js",
)

# Tracked in git, but deliberately not released. `check` reports tracked files that no list knows.
NOT_RELEASED = (
    ".devcontainer/", ".github/", ".urban_flow/", "UrbanFlow-RealFrames/", "UrbanFlow-SimTraining/",
    "VIT_SimTraining/", "VIT_SimTraining_Exact/", "blender/", "backend/tests/", "frontend/test/", "frontend/.lovable/",
    "frontend/.wrangler/", "frontend/.prettierrc",
    "frontend/.prettierignore", "frontend/AGENTS.md", "frontend/roadmap.md", "backend/requirements-dev.txt",
    "backend/run-backend-dev.ps1", "build_setup_exe.py", "make_standalone_zip.py", "windows_signing.py", "update_packaging.py", "update_public_key.xml", "vit_sim/launch.cjs", "vit_sim/launch.py",
) + DEVELOPMENT_ONLY


# ---- 2. names ----------------------------------------------------------------------------------------------------
CREDENTIAL_SUFFIXES = {
    ".pem", ".key", ".pfx", ".p12", ".pkcs12", ".p8", ".jks", ".keystore", ".ppk", ".pvk", ".snk", ".der", ".kdbx", ".ovpn",
    ".env", ".token", ".secret", ".secrets",
}
CREDENTIAL_NAMES = (
    ".env", ".env.*", ".env[-_]*", "*.local", ".dev.vars*", ".npmrc", ".pypirc", ".netrc", "_netrc", ".git-credentials",
    ".htpasswd", ".pgpass", ".bridge_token*", ".urban_flow_token*", ".retired_api_tokens*", ".*token", ".*secret*",
    "bridge_token*", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "secrets.json",
    "secrets.y*ml", "secrets.toml", "secrets.txt", "passwords.*", "password.txt", "service[-_]account*.json",
    "client_secret*.json",
)
CREDENTIAL_FILES = ("credentials", "credentials.*")  # the file itself; credentials.py is a normal code module
CODE_SUFFIXES = {".py", ".pyi", ".js", ".ts", ".tsx", ".jsx", ".cjs", ".mjs", ".h", ".cs", ".map"}
TEMPLATE_NAMES = {".env.example"}
# Files that the running app or its documented setup keeps in these exact places on a developer's computer.
# They never enter a release. They do not stop a local build, but `--strict` (CI) refuses them too.
LOCAL_STATE = {
    "backend/.env", "frontend/.env", "frontend/.env.local", "backend/.urban_flow_token", "backend/.retired_api_tokens",
}
# Never shipped and never searched: too large or full of other people's files
PRUNED = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".output", ".nitro", ".tanstack", ".vinxi",
    ".analysis_cache",
}
PRUNED_PATHS = {
    "backend/uploads", "backend/reports", "backend/data", "backend/logs", "simulator/data/clips", "dist-zip",
}
_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$")


def _plain(name: str) -> str:
    """The name as a person or another system would read it: decoded, normalized, lower case."""
    for _ in range(3):
        name = unquote(name)
    return unicodedata.normalize("NFKC", name).lower().rstrip(". ")


def unsafe_path(rel: str) -> Optional[str]:
    """Why a path could leave the target folder or hide its real name."""
    if not rel or rel.startswith(("/", "\\")) or "\\" in rel or ":" in rel:
        return "is not a plain relative path"
    for part in rel.split("/"):
        if part in ("", ".", ".."):
            return "contains path traversal"
        if part != part.rstrip(". ") or _RESERVED.match(part):
            return "has a name that Windows changes"
        if any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") for c in part):
            return "has invisible characters in its name"
    return None


def credential_name(rel: str) -> Optional[str]:
    """Why the name says 'credential'. Looks at every part of the path."""
    if rel in RUNTIME_CA_FILES:
        return None
    parts = _plain(rel).split("/")
    if os.path.splitext(parts[-1])[1] not in CODE_SUFFIXES and any(fnmatch.fnmatchcase(parts[-1], p) for p in CREDENTIAL_FILES):
        return "credential or local configuration file"
    for i, part in enumerate(parts):
        if i == len(parts) - 1 and part in TEMPLATE_NAMES:
            continue
        if any(fnmatch.fnmatchcase(part, pattern) for pattern in CREDENTIAL_NAMES):
            return "credential or local configuration file"
        # key.pem, but also key.pem.bak and prod.env.txt
        if "." in part and {f".{s}" for s in part.split(".")[1:]} & CREDENTIAL_SUFFIXES:
            return "key, certificate or environment file"
    return None


def approved(rel: str) -> bool:
    """True if the allowlist names this file. `rel` uses forward slashes."""
    if unsafe_path(rel) or credential_name(rel):
        return False
    if rel in FILES:
        return True
    suffix = os.path.splitext(rel)[1].lower()
    if suffix in JUNK_SUFFIXES or "/__pycache__/" in f"/{rel}" or rel.startswith(DEVELOPMENT_ONLY):
        return False
    if rel.startswith(RUNTIME + "/"):
        return not rel.startswith(RUNTIME_SKIP)
    if any(part.startswith(".") for part in _plain(rel).split("/")):
        return False
    folder = rel.rpartition("/")[0]
    for tree, suffixes in TREES.items():
        inside = folder == tree[:-2] if tree.endswith("/*") else f"{folder}/".startswith(f"{tree}/")
        if inside and suffix in suffixes:
            return True
    return False


# ---- 3. collecting without leaving the folder ----------------------------------------------------------------------
def _is_link(entry: Path) -> bool:
    info = os.lstat(entry)
    if stat.S_ISLNK(info.st_mode):
        return True
    # Windows junctions. Cloud placeholders (OneDrive) are reparse points too, but no links.
    return getattr(info, "st_reparse_tag", 0) in (
        getattr(stat, "IO_REPARSE_TAG_SYMLINK", -1), getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1),
    )


@dataclass
class Selection:
    files: dict[str, Path] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)  # neither approved nor suspicious
    local_state: list[str] = field(default_factory=list)
    old_builds: list[str] = field(default_factory=list)  # approved kind, but no page loads them


def _shown(text: str) -> str:
    return text.encode("unicode_escape").decode("ascii")


PAGE = "frontend/dist/client/"


def _leave_out_old_builds(found: Selection) -> None:
    """Every build gives its scripts new names, so those of earlier builds stay in the folder. They are old code
    without later fixes. Only what the page can load is released: from index.html, file by file."""
    bundles = {rel.rpartition("/")[2].encode(): rel for rel in found.files
               if rel.startswith(PAGE + "assets/") and rel.endswith((".js", ".css"))}
    waiting, used = [PAGE + "index.html"], set()
    while waiting:
        path = found.files.get(waiting.pop())
        content = path.read_bytes() if path else b""
        for name, rel in bundles.items():
            if rel not in used and name in content:
                used.add(rel)
                waiting.append(rel)
    page = found.files.get(PAGE + "index.html")
    for name in sorted(set(re.findall(rb"/assets/([\w.-]+\.(?:js|css))", page.read_bytes() if page else b""))):
        if name not in bundles:
            found.problems.append(f"{PAGE}assets/{name.decode()}: index.html needs this file, but it is missing. Build the page again")
    found.old_builds = sorted(set(bundles.values()) - used)
    for rel in found.old_builds:
        del found.files[rel]


def collect(root: Path) -> Selection:
    """Sort all files below root. Links are never followed."""
    root = Path(root).resolve(strict=True)
    found = Selection()

    def walk(folder: Path, prefix: str) -> None:
        with os.scandir(folder) as entries:
            items = sorted(entries, key=lambda e: e.name)
        for item in items:
            rel, path = prefix + item.name, Path(item.path)
            in_runtime = rel.startswith(RUNTIME + "/")  # there, "venv" is a module of Python
            if (item.name.lower() in PRUNED and (not in_runtime or item.name == "__pycache__")) or (
                rel in PRUNED_PATHS and not _is_link(path)
            ):
                # Only the placeholder that keeps the empty folder
                keep = f"{rel}/.gitkeep"
                if keep in FILES and (path / ".gitkeep").is_file() and not _is_link(path / ".gitkeep"):
                    found.files[keep] = path / ".gitkeep"
                continue
            if _is_link(path):
                found.problems.append(f"{_shown(rel)}: links are not allowed in a release folder")
            elif item.is_dir(follow_symlinks=False):
                if f"{rel}/" not in RUNTIME_SKIP:
                    walk(path, rel + "/")
            elif not stat.S_ISREG(os.lstat(path).st_mode):
                found.problems.append(f"{_shown(rel)}: not a regular file")
            elif rel in LOCAL_STATE:
                found.local_state.append(rel)
            elif reason := unsafe_path(rel):
                found.problems.append(f"{_shown(rel)}: {reason}")
            elif reason := credential_name(rel):
                found.problems.append(f"{_shown(rel)}: {reason}")
            elif approved(rel):
                found.files[rel] = path
            else:
                found.left_out.append(rel)

    walk(root, "")
    _leave_out_old_builds(found)
    return found


def _open_inside(root: Path, rel: str, path: Path) -> BinaryIO:
    """Open a collected file. A link that was put in its place since then is refused."""
    if _is_link(path) or not path.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
        raise ReleaseBlocked([f"{_shown(rel)}: leaves the approved folder"])
    return path.open("rb")


# ---- 4. contents -------------------------------------------------------------------------------------------------
_CHUNK, _OVERLAP = 4 * 1024 * 1024, 8192
# Searched in every file, also in programs and models. The first item is a fast filter.
STRONG = (
    (b"PRIVATE KEY", re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?:\\r|\\n|[\s\"'+,])*(?:[A-Za-z-]+: [^\r\n]*[\r\n]+)*(?:\\r|\\n|[A-Za-z0-9+/=\s]){64}"), "private key"),
    (b"<RSAKeyValue>", re.compile(rb"<RSAKeyValue>[A-Za-z0-9+/=<>\s]{0,4000}<(?:D|P|Q)>[A-Za-z0-9+/=\s]{40}"), "private key"),  # .NET, UF-08
    (b"PuTTY-User-Key-File", re.compile(rb"PuTTY-User-Key-File-\d: \S+[\s\S]{0,4000}Private-Lines:"), "private key"),
    (b"AKIA", re.compile(rb"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}(?![A-Za-z0-9])"), "AWS access key"),
    (b"AIza", re.compile(rb"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}(?![A-Za-z0-9_-])"), "Google API key"),
    *((literal, re.compile(rb"(?<![A-Za-z0-9])" + literal + rb"[A-Za-z0-9_]{36,}"), "GitHub token")
      for literal in (b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_", b"github_pat_")),
    (b"sk-", re.compile(rb"(?<![A-Za-z0-9-])sk-(?:ant-|proj-)?[A-Za-z0-9_-]*[0-9][A-Za-z0-9_-]{24,}"), "API key"),
    (b"_live_", re.compile(rb"(?<![A-Za-z0-9])[sr]k_live_[A-Za-z0-9]{16,}"), "Stripe key"),
    (b"\x2a\x86\x48\x86\xf7\x0d\x01\x0c", re.compile(rb"\x2a\x86\x48\x86\xf7\x0d\x01\x0c"), "certificate file with a private key"),
    (b"xox", re.compile(rb"(?<![A-Za-z0-9])xox[abprs]-[A-Za-z0-9-]{20,}"), "Slack token"),
)
LIBRARY_EXCEPTION = "certificate file with a private key"  # OpenSSL itself contains the number of this format
# Only in our own text files: library code is full of examples
_KEYWORD = r"(?:password|passwd|passphrase|secret|api[_-]?key|access[_-]?key|private[_-]?key|auth[_-]?token|access[_-]?token|bridge[_-]?token|api[_-]?token)"
_NAME = rf"[\w.-]*{_KEYWORD}"
ASSIGNED = re.compile(rf"(?i){_KEYWORD}[\"']?\s*(?::\s*str\s*)?(?:=(?!=)|:)\s*([\"'`])(?P<value>[^\"'`\r\n]{{6,200}})\1")
CONFIGURED = re.compile(rf"(?im)^[ \t]*(?:export[ \t]+|set[ \t]+\"?|\$env:)?{_NAME}[ \t]*[=:][ \t]*(?P<value>[^\s\"'#<$%{{(\[][^\s\"'#]{{5,}})")
URL_LOGIN = re.compile(r"(?i)\b[a-z][a-z0-9+.-]{2,20}://[^\s/:@\"'<>{}$]+:(?P<value>[^\s/@\"'<>{}$]{3,})@[\w.-]+")
CONFIG_TYPES = {".example", ".txt", ".toml", ".yml", ".yaml", ".ini", ".cfg", ".bat", ".ps1", ".sh", ".md", ".env", ""}
TEXT_TYPES = CONFIG_TYPES | {".py", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx", ".json", ".html", ".css", ".vbs", ".cs", ".xml", ".sumocfg", ".manifest", ".csv", ".svg"}
_PLACEHOLDER = re.compile(r"(?i)^(?:<.*>|\[.*\]|\*+|x{4,}|\.{3,}|(?:your|my|the)[-_ ].*|change[-_ ]?me.*|replace[-_ ].*|.*example.*|.*placeholder.*|none|null|true|false|undefined|required|optional)$")
_OWN_NAME = re.compile(rf"(?i)^[\w.-]*(?:{_KEYWORD}|token|pass|pwd)[\w.-]*[.:?!]?$")  # password: "Password", "current-password"


def _is_value(value: str) -> bool:
    """Tell a secret from a placeholder, a label, a sentence or a reference to a variable."""
    value = value.strip()
    if _PLACEHOLDER.match(value) or re.search(r"\$\{|\{\{|%\w+%|os\.(?:getenv|environ)|process\.env|import\.meta", value):
        return False
    label = _OWN_NAME.match(value) and not re.search(r"\d", value)
    return not label and " " not in value


def _text(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if data[:3] == b"\xef\xbb\xbf":
        data = data[3:]
    if data[:200].count(0) > len(data[:200]) // 4:  # UTF-16 without a mark
        return data.decode("utf-16-le" if data[1:2] == b"\0" else "utf-16-be", "replace")
    return data.decode("utf-8", "replace")


def machine_secrets(roots: Iterable[Path] = ()) -> list[bytes]:
    """The real credentials of this computer, to prove that no packaged file contains one of them."""
    values: set[str] = set()
    data = Path(os.getenv("LOCALAPPDATA") or Path.home())
    token_files = [data / "UrbanFlow" / ".bridge_token", data / "Urban Flow" / "data" / ".urban_flow_token"]
    settings_files = []
    for root in roots:
        token_files += [root / "backend" / ".urban_flow_token", root / ".bridge_token"]
        settings_files += [root / "backend" / ".env", root / "frontend" / ".env", root / "frontend" / ".env.local"]
    if custom := os.getenv("URBAN_FLOW_DATA_DIR", "").strip():
        token_files.append(Path(custom) / ".urban_flow_token")
    for path in token_files:
        if path.is_file():
            values.update(re.findall(r"[A-Za-z0-9_-]{32,}", _text(path.read_bytes())))
    named = re.compile(rf"(?i)^\s*(?:export\s+)?({_NAME})\s*=\s*[\"']?([^\"'#\r\n]+)")
    for path in settings_files:
        if path.is_file():
            values.update(m[2].strip() for line in _text(path.read_bytes()).splitlines() if (m := named.match(line)))
    values.update(v for k, v in os.environ.items() if k.startswith(("URBAN_FLOW", "URBANFLOW")) and "TOKEN" in k)
    values.update(os.getenv(k, "") for k in ("URBAN_FLOW_SIGN_PFX_BASE64", "URBAN_FLOW_SIGN_PFX_PASSWORD", "URBAN_FLOW_UPDATE_KEY"))
    patterns: list[bytes] = []
    for value in values:
        if len(value) >= 8 and not _PLACEHOLDER.match(value):
            raw = value.encode()
            patterns += [raw, value.encode("utf-16-le"), base64.b64encode(raw).rstrip(b"=")]
    return patterns


def scan(rel: str, stream: BinaryIO, known: Iterable[bytes] = ()) -> tuple[list[str], str, int]:
    """Read a file once. Returns the kinds of secrets in it, its SHA-256 and its size."""
    own = not rel.startswith(RUNTIME + "/")
    suffix = os.path.splitext(rel)[1].lower()
    as_text = own and suffix in TEXT_TYPES
    digest, size, tail, kinds, whole = hashlib.sha256(), 0, b"", set(), []
    while chunk := stream.read(_CHUNK):
        digest.update(chunk)
        size += len(chunk)
        window = tail + chunk
        for literal, pattern, kind in STRONG:
            if kind not in kinds and literal in window and (own or kind != LIBRARY_EXCEPTION) and pattern.search(window):
                kinds.add(kind)
        if any(secret in window for secret in known):
            kinds.add("credential of this computer")
        tail = window[-_OVERLAP:]
        if as_text:
            whole.append(chunk)
    if as_text:
        data = b"".join(whole)
        text = _text(data)
        if b"\0" in data[:200]:  # the byte patterns above do not match UTF-16
            kinds.update(kind for _, pattern, kind in STRONG if pattern.search(text.encode("utf-8", "replace")))
        searches = [(ASSIGNED, "password or key in the text"), (URL_LOGIN, "address with a password")]
        if suffix in CONFIG_TYPES:
            searches.append((CONFIGURED, "password or key in the text"))
        for pattern, kind in searches:
            if any(_is_value(m["value"]) for m in pattern.finditer(text)):
                kinds.add(kind)
    return sorted(kinds), digest.hexdigest(), size


# ---- building and checking archives --------------------------------------------------------------------------------
def select_release(work_dir: Path, source_dir: Optional[Path] = None, strict: bool = False,
                   report: Callable[[str], None] = print) -> tuple[dict[str, Path], dict[str, Path]]:
    """
    The approved files as {path in the archive: file}, and the folder each one belongs to.

    Our own files come from work_dir. source_dir, normally an installed app, only adds what git does not hold: the
    bundled Python, models and programs. Old code of an installation is never packaged.
    """
    work_dir = Path(work_dir).resolve(strict=True)
    folders = [work_dir]
    if source_dir and Path(source_dir).resolve(strict=True) != work_dir:
        folders.append(Path(source_dir).resolve(strict=True))
    files: dict[str, Path] = {}
    origin: dict[str, Path] = {}
    problems: list[str] = []
    for folder in folders:
        found = collect(folder)
        problems += found.problems
        for rel in found.local_state:
            if strict:
                problems.append(f"{rel}: local configuration, not allowed in a strict build")
            else:
                report(f"Left out, local configuration: {rel}")
        report(f"{len(found.files)} files approved, {len(found.left_out)} not on the release list ({folder.name})")
        if found.old_builds and folder == work_dir:
            report(f"Left out, scripts of earlier page builds: {len(found.old_builds)}")
            known = machine_secrets(folders)
            for rel in found.old_builds:  # a secret in one was built on this computer and needs attention all the same
                with _open_inside(folder, rel, folder / rel) as stream:
                    problems += [f"{_shown(rel)}: contains a {kind}" for kind in scan(rel, stream, known)[0]]
        for rel, path in found.files.items():
            if folder is not work_dir and not (
                rel.startswith(RUNTIME + "/") or rel.endswith((".pt", ".torchscript", ".exe"))
            ):
                continue
            if rel not in files:
                files[rel], origin[rel] = path, folder
    if problems:
        raise ReleaseBlocked(problems)
    missing = [rel for rel in REQUIRED if rel not in files]
    if missing:
        raise ReleaseBlocked(f"{rel}: required file is missing" for rel in missing)
    if not any(rel.startswith(RUNTIME + "/") for rel in files):
        report("WARNING: no bundled Python (backend/python). The target computer needs its own Python.")
    return files, origin


def _manifest(entries: dict[str, tuple[int, str]]) -> bytes:
    return json.dumps(
        {
            "format": MANIFEST_FORMAT,
            "file_count": len(entries),
            "files": [{"path": rel, "size": size, "sha256": sha} for rel, (size, sha) in sorted(entries.items())],
        },
        ensure_ascii=True, indent=1,
    ).encode("ascii")


def build_archive(output: Path, files: dict[str, Path], origin: dict[str, Path], prefix: str = "",
                  report: Callable[[str], None] = print) -> Path:
    """Write the archive under a temporary name, check it, then give it its real name. Also writes the manifest
    next to it. An existing archive stays untouched when the check fails."""
    output = Path(output)
    partial = output.with_name(output.name + ".partial")
    entries: dict[str, tuple[int, str]] = {}
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            for number, (rel, path) in enumerate(sorted(files.items()), 1):
                digest, size = hashlib.sha256(), 0
                with _open_inside(origin[rel], rel, path) as source:
                    info = zipfile.ZipInfo.from_file(path, prefix + rel, strict_timestamps=False)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with archive.open(info, "w") as target:
                        while chunk := source.read(_CHUNK):
                            digest.update(chunk)
                            size += len(chunk)
                            target.write(chunk)
                entries[rel] = (size, digest.hexdigest())
                if number % 5000 == 0:
                    report(f"Packaged {number} files...")
            archive.writestr(prefix + MANIFEST_NAME, _manifest(entries))
        verify_archive(partial, prefix, machine_secrets({ROOT_DIR, *origin.values()}), report)
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)
    output.with_name(output.stem + ".manifest.json").write_bytes(_manifest(entries))
    return output


def verify_archive(path: Path, prefix: str = "", known: Optional[Iterable[bytes]] = None,
                   report: Callable[[str], None] = print) -> dict[str, tuple[int, str]]:
    """The final check. Trusts nothing about how the archive was made. Raises ReleaseBlocked."""
    known = machine_secrets([ROOT_DIR]) if known is None else list(known)
    problems: list[str] = []
    seen: set[str] = set()
    actual: dict[str, tuple[int, str]] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            try:
                manifest = json.loads(archive.read(prefix + MANIFEST_NAME))
                listed = {f["path"]: (f["size"], f["sha256"]) for f in manifest["files"]}
                if manifest["format"] != MANIFEST_FORMAT or not manifest["file_count"] == len(manifest["files"]) == len(listed):
                    raise ValueError
            except (KeyError, ValueError, TypeError):
                raise ReleaseBlocked([
                    f"{Path(path).name}: no valid {MANIFEST_NAME}. Archives of older versions were never checked, build a new one."
                ]) from None
            for info in archive.infolist():
                name = info.orig_filename
                shown = _shown(name)
                rel = name[len(prefix):] if name.startswith(prefix) else None
                if rel is None or unsafe_path(rel):
                    problems.append(f"{shown}: unsafe path in the archive")
                    continue
                if _plain(rel) in seen:
                    problems.append(f"{shown}: twice in the archive")
                seen.add(_plain(rel))
                if stat.S_ISLNK(info.external_attr >> 16):
                    problems.append(f"{shown}: link in the archive")
                    continue
                if rel == MANIFEST_NAME:
                    continue
                if not approved(rel):
                    problems.append(f"{shown}: {credential_name(rel) or 'not on the release list'}")
                    continue
                with archive.open(info) as stream:
                    kinds, sha, size = scan(rel, stream, known)
                actual[rel] = (size, sha)
                problems += [f"{shown}: contains a {kind}" for kind in kinds]
                if listed.get(rel) != (size, sha):
                    problems.append(f"{shown}: differs from the manifest")
            problems += [f"{_shown(rel)}: in the manifest but not in the archive" for rel in listed.keys() - actual.keys()]
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, OSError) as exc:
        raise ReleaseBlocked([f"{Path(path).name}: the archive cannot be read ({type(exc).__name__})"]) from exc
    if problems:
        raise ReleaseBlocked(problems)
    report(f"Security check passed: {len(actual)} files, names, hashes and contents ({Path(path).name})")
    return actual


# ---- command line --------------------------------------------------------------------------------------------------
def _tracked(root: Path) -> Iterator[str]:
    result = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
    return iter(result.stdout.decode("utf-8").split("\0")[:-1])


def check(root: Path, strict: bool = False, report: Callable[[str], None] = print) -> None:
    """Everything that can be checked without building: used by CI for every commit."""
    files, origin = select_release(root, strict=strict, report=report)
    known, problems = machine_secrets([root]), []
    for rel, path in files.items():
        with _open_inside(origin[rel], rel, path) as stream:
            problems += [f"{_shown(rel)}: contains a {kind}" for kind in scan(rel, stream, known)[0]]
    try:
        for rel in _tracked(root):
            if rel.rpartition("/")[2] == ".gitignore" or not (root / rel).exists():
                continue
            if reason := credential_name(rel):
                problems.append(f"{_shown(rel)}: {reason} in git")
            elif not approved(rel) and not rel.startswith(NOT_RELEASED):
                problems.append(f"{_shown(rel)}: new kind of file. Add it to the release list or to NOT_RELEASED in release_packaging.py")
    except (OSError, subprocess.CalledProcessError):
        if strict:
            problems.append("git ls-files failed, so the tracked files could not be checked")
        else:
            report("WARNING: this is not a git checkout, tracked files were not checked")
    if problems:
        raise ReleaseBlocked(problems)
    report(f"Release check passed: {len(files)} files")


def stage(target: Path, root: Path = ROOT_DIR, report: Callable[[str], None] = print) -> None:
    """Copy the approved files into a folder. All contents are checked before the first file is copied."""
    target = Path(target).absolute()
    if target.resolve().is_relative_to(root.resolve()):
        raise ReleaseBlocked([f"{target.name}: the target must be outside the project folder"])
    files, origin = select_release(root, report=report)
    known, hashes, problems = machine_secrets([root]), {}, []
    for rel, path in files.items():
        with _open_inside(origin[rel], rel, path) as stream:
            kinds, sha, size = scan(rel, stream, known)
        hashes[rel] = (size, sha)
        problems += [f"{_shown(rel)}: contains a {kind}" for kind in kinds]
    if problems:
        raise ReleaseBlocked(problems)
    for rel, path in files.items():
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.parent.resolve().is_relative_to(target.resolve()) or destination.is_symlink():
            raise ReleaseBlocked([f"{_shown(rel)}: a link in the target folder leads elsewhere"])
        shutil.copy2(path, destination)
        with destination.open("rb") as copy:
            if hashlib.file_digest(copy, "sha256").hexdigest() != hashes[rel][1]:
                raise ReleaseBlocked([f"{_shown(rel)}: changed while it was copied"])
    (target / MANIFEST_NAME).write_bytes(_manifest(hashes))
    report(f"Copied {len(files)} files")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Release security checks of Urban Flow")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").add_argument("--strict", action="store_true")
    verify = commands.add_parser("verify")
    verify.add_argument("archive", type=Path)
    verify.add_argument("--prefix", default="")
    commands.add_parser("stage").add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            check(ROOT_DIR, args.strict)
        elif args.command == "verify":
            verify_archive(args.archive, args.prefix)
        else:
            stage(args.folder)
    except ReleaseBlocked as blocked:
        print(blocked, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
