# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Writes the lock files that CI installs from (UF-18). Run it after a change of backend/requirements*.txt:

    python .github/locks/update_locks.py

Every package gets its exact version and the SHA-256 of its file for Windows and Python 3.13. backend/requirements.lock
gives the versions. Nothing is installed.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1] / "backend"
LOCKS = {
    "backend.txt": ["-r", str(BACKEND / "requirements-dev.txt")],
    "pytest.txt": ["pytest"],
}


def lock(wanted: list[str]) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--dry-run", "--ignore-installed",
             "--index-url", "https://pypi.org/simple", "--only-binary=:all:", "--python-version", "3.13", "--platform", "win_amd64",
             "--target", tmp, "--report", str(report), "-c", str(BACKEND / "requirements.lock"), *wanted],
            check=True,
        )
        packages = json.loads(report.read_text(encoding="utf-8"))["install"]
    lines = [
        f"{p['metadata']['name']}=={p['metadata']['version']} --hash=sha256:{p['download_info']['archive_info']['hashes']['sha256']}"
        for p in packages
    ]
    return "\n".join(sorted(lines, key=str.lower)) + "\n"


if __name__ == "__main__":
    for name, wanted in LOCKS.items():
        text = "# Urban Flow: made by update_locks.py for Windows x64 and Python 3.13. Do not edit.\n" + lock(wanted)
        (HERE / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"{name}: {text.count('==')} packages")
