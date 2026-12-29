# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
UF-16: the real installer (setup_form.cs), compiled with a small payload and run in temporary folders.

The installer closes running programs of the target folder. The tests look only at the list of these programs and take
the step itself out, so that nothing of this computer can be closed. Only the build and Windows are needed.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
SOURCE = ROOT / "setup_form.cs"
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
if sys.platform != "win32" or not CSC.is_file():
    pytest.skip("needs Windows and its C# compiler", allow_module_level=True)
if not (ROOT / "build_setup_exe.py").is_file():
    pytest.skip("this copy cannot build an installer", allow_module_level=True)
import build_setup_exe  # noqa: E402

FILES = {"launch_app.py": b"new", "backend/main.py": b"new", "frontend/electron/main.cjs": b"new", "Urban Flow.vbs": b"new"}
CLOSE = "CloseExistingProcesses(targetDir);"
DRIVER = """
using System; using System.Diagnostics; using UrbanFlowSetup;
class Driver { static int Main(string[] a) {
    if (a[0] == "programs") { foreach (Process p in SetupForm.ProcessesOf(a[1])) Console.WriteLine(p.Id); return 0; }
    return SetupForm.PerformInstallationCore(a[1], false, false, (pct, text) => { if (pct < 0) Console.WriteLine(text); }, true) ? 0 : 1; } }
"""


def compile_cs(out: Path, *files: Path, payload: Path | None = None) -> Path:
    command = [str(CSC), "/nologo", f"/out:{out}", "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll"]
    if payload:
        command += ["/main:Driver", f"/resource:{payload},urban_flow_payload.zip"]
    done = subprocess.run([*command, *map(str, files)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
    return out


def make(folder: Path, files=FILES, change=lambda payload: None) -> Path:
    folder.mkdir()
    payload = folder / "payload.zip"
    with zipfile.ZipFile(payload, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    source = build_setup_exe.installer_source(SOURCE, payload)
    assert source.count(CLOSE) == 1
    (folder / "setup.cs").write_text(source.replace(CLOSE, ""), encoding="utf-8-sig")
    (folder / "driver.cs").write_text(DRIVER)
    change(payload)
    return compile_cs(folder / "driver.exe", folder / "setup.cs", folder / "driver.cs", payload=payload)


@pytest.fixture(scope="module")
def installer(tmp_path_factory):
    exe = make(tmp_path_factory.mktemp("installer") / "x")

    def install(target, exe=exe, cwd=None):
        done = subprocess.run([str(exe), "install", str(target)], capture_output=True, text=True, timeout=60, cwd=cwd)
        return done.returncode == 0, done.stdout
    install.exe = exe
    return install


def installed(target: Path) -> dict:
    return {name: (target / name).read_bytes() for name in FILES if (target / name).is_file()}


# ---- normal use ------------------------------------------------------------------------------------------------
def test_installation_and_upgrade_keep_the_files_of_the_user(installer, tmp_path):
    target = tmp_path / "My Programs" / "Urban Flow"
    assert installer(target) == (True, "")
    assert installed(target) == FILES
    own = {target / "backend" / "uploads" / "road.mp4": b"video", target / "backend" / ".env": b"settings", target / "notes.txt": b"notes"}
    for path, data in own.items():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    (target / "launch_app.py").write_bytes(b"old and longer")
    os.chmod(target / "launch_app.py", 0o444)
    assert installer(target)[0]
    assert installed(target) == FILES and all(path.read_bytes() == data for path, data in own.items())
    assert not list(target.rglob("*.new-*"))


def test_an_empty_folder_and_a_failed_first_installation_can_be_used(installer, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert installer(empty)[0]
    failed = tmp_path / "failed"
    failed.mkdir()
    (failed / "install.log").write_text("[x] Starting Urban Flow extraction to: x")
    (failed / "backend").mkdir()
    assert installer(failed)[0]


# ---- the target folder -----------------------------------------------------------------------------------------
def test_a_folder_with_other_files_is_refused_and_not_touched(installer, tmp_path):
    folder = tmp_path / "Documents"
    folder.mkdir()
    (folder / "launch_app.py").write_text("my own work")
    (folder / "thesis.docx").write_text("my thesis")
    ok, text = installer(folder)
    assert not ok and "other files" in text
    assert sorted(p.name for p in folder.iterdir()) == ["launch_app.py", "thesis.docx"]
    assert (folder / "launch_app.py").read_text() == "my own work"


@pytest.mark.parametrize("target", [
    "C:\\", "C:", "\\\\localhost\\share\\Urban Flow", "\\\\?\\C:\\uf16-test", "\\\\.\\C:\\uf16-test", os.environ["SystemRoot"], os.environ["USERPROFILE"],
    "C:\\uf16|test", "C:\\uf16:test", "", "   "])
def test_dangerous_and_invalid_targets_are_refused(installer, tmp_path, target):
    ok, text = installer(target, cwd=tmp_path)
    assert not ok and text.startswith("Installation error:")
    assert not Path("C:/install.log").exists() and not Path("C:/uf16-test").exists() and list(tmp_path.iterdir()) == []


def test_a_link_as_target_is_refused(installer, tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], check=True, capture_output=True)
    assert not installer(link)[0] and list(real.iterdir()) == []


def test_a_link_inside_the_installation_is_refused_before_anything_is_written(installer, tmp_path):
    target, other = tmp_path / "Urban Flow", tmp_path / "other"
    other.mkdir()
    assert installer(target)[0]
    shutil.rmtree(target / "backend")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(target / "backend"), str(other)], check=True, capture_output=True)
    (target / "launch_app.py").write_bytes(b"old")
    assert not installer(target)[0]
    assert list(other.iterdir()) == [] and (target / "launch_app.py").read_bytes() == b"old"


# ---- permissions -----------------------------------------------------------------------------------------------
def writers(folder: Path) -> str:
    text = subprocess.run(["icacls", str(folder)], capture_output=True, text=True).stdout
    return "\n".join(line for line in text.splitlines() if re.search(r"\((F|M|W|WD|.*,(M|W|WD).*)\)", line))


def open_to_everybody(folder: Path) -> Path:
    folder.mkdir()
    subprocess.run(["icacls", str(folder), "/grant", "*S-1-5-11:(OI)(CI)M"], check=True, capture_output=True)  # like C:\
    return folder


@pytest.mark.parametrize("existing", [False, True])
def test_other_users_of_the_computer_cannot_change_the_program(installer, tmp_path, existing):
    parent = open_to_everybody(tmp_path / "like-drive-c")
    target = parent / "Urban Flow"
    if existing:  # installed by an earlier version
        (target / "backend").mkdir(parents=True)
        (target / "launch_app.py").write_bytes(b"old")
        (target / "install.log").write_text("Starting Urban Flow extraction")
    me = subprocess.run(["whoami"], capture_output=True, text=True).stdout.strip().split("\\")[-1].lower()
    name = subprocess.run(["powershell", "-NoProfile", "-Command", "(New-Object Security.Principal.SecurityIdentifier 'S-1-5-11').Translate([Security.Principal.NTAccount]).Value"],
                          capture_output=True, text=True).stdout.strip()
    assert name in writers(parent)
    assert installer(target)[0]
    for path in (target, target / "backend", target / "backend" / "main.py", target / "launch_app.py"):
        assert name not in writers(path), path
        assert me in writers(path).lower(), path
    (target / "backend" / "uploads").mkdir()  # the app itself can still write
    assert installer(target)[0]


def test_the_permissions_of_a_private_folder_are_not_changed(installer, tmp_path):
    before = subprocess.run(["icacls", str(tmp_path)], capture_output=True, text=True).stdout
    assert installer(tmp_path / "Urban Flow")[0]
    child = subprocess.run(["icacls", str(tmp_path / "Urban Flow")], capture_output=True, text=True).stdout
    parent_aces = {line.replace(str(tmp_path), "").replace("(I)", "").strip() for line in before.splitlines() if ":(" in line}
    child_aces = {line.replace(str(tmp_path / "Urban Flow"), "").replace("(I)", "").strip() for line in child.splitlines() if ":(" in line}
    assert child_aces == parent_aces
    assert subprocess.run(["icacls", str(tmp_path)], capture_output=True, text=True).stdout == before


# ---- the payload ------------------------------------------------------------------------------------------------
def test_a_changed_payload_is_refused_before_anything_is_written(installer, tmp_path):
    def change(payload):
        with zipfile.ZipFile(payload, "a") as archive:
            archive.writestr("backend/evil.py", "evil")
    target = tmp_path / "Urban Flow"
    ok, text = installer(target, make(tmp_path / "bad", change=change))
    assert not ok and "damaged or was changed" in text and not target.exists()


def test_an_installer_without_a_checksum_installs_nothing(installer, tmp_path, monkeypatch):
    monkeypatch.setattr(build_setup_exe, "installer_source", lambda source, payload: source.read_text(encoding="utf-8"))
    assert not installer(tmp_path / "Urban Flow", make(tmp_path / "bad"))[0] and not (tmp_path / "Urban Flow").exists()


@pytest.mark.parametrize("name", ["../evil.txt", "backend/../../evil.txt", "C:/evil.txt", "/evil.txt", "backend/x.py:stream"])
def test_a_payload_with_a_path_outside_is_refused(installer, tmp_path, name):
    target = tmp_path / "in" / "Urban Flow"
    assert not installer(target, make(tmp_path / "bad", {**FILES, name: b"evil"}))[0]
    assert not target.exists() and not list(tmp_path.rglob("evil.txt"))


def test_a_file_that_cannot_be_written_is_an_error(installer, tmp_path):
    """It was counted as installed if it had the same size, and ignored otherwise."""
    target = tmp_path / "Urban Flow"
    assert installer(target)[0]
    (target / "backend" / "main.py").write_bytes(b"OLD")
    holder = compile_cs(tmp_path / "hold.exe", _write(tmp_path / "hold.cs", """
        class Hold { static void Main(string[] a) { using (System.IO.File.Open(a[0], System.IO.FileMode.Open, System.IO.FileAccess.Read, System.IO.FileShare.Read)) {
            System.Console.WriteLine("held"); System.Console.In.ReadLine(); } } }"""))
    process = subprocess.Popen([str(holder), str(target / "backend" / "main.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        process.stdout.readline()
        ok, text = installer(target)
        assert not ok and "backend/main.py" in text
        assert (target / "backend" / "main.py").read_bytes() == b"OLD" and not list(target.rglob("*.new-*"))
    finally:
        process.communicate("\n", timeout=10)
    assert installer(target)[0] and installed(target) == FILES


def _write(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


# ---- other programs --------------------------------------------------------------------------------------------
def test_only_programs_of_the_target_folder_are_closed(installer, tmp_path):
    source = _write(tmp_path / "wait.cs", "class Wait { static void Main() { System.Console.In.ReadLine(); } }")
    target = tmp_path / "Urban Flow"
    places = {"own": target / "bin" / "electron.exe", "other": tmp_path / "Urban Flow notes" / "electron.exe",
              "same name": tmp_path / "elsewhere" / "Urban Flow.exe", "own tool": target / "bin" / "tool.exe"}
    running = {}
    try:
        for name, exe in places.items():
            exe.parent.mkdir(parents=True, exist_ok=True)
            compile_cs(exe, source)
            running[name] = subprocess.Popen([str(exe)], stdin=subprocess.PIPE)
        found = subprocess.run([str(installer.exe), "programs", str(target)], capture_output=True, text=True).stdout.split()
        assert found == [str(running["own"].pid)]
    finally:
        for process in running.values():
            process.communicate(b"\n", timeout=10)


def test_the_updater_uses_the_same_rule():
    source = (ROOT / "updater.cs").read_text(encoding="utf-8")
    assert source.count("GetProcessesByName(") == 1 and "MainModule.FileName.StartsWith(folder" in source


# ---- the sources ----------------------------------------------------------------------------------------------
def test_the_installer_starts_windows_programs_by_their_full_path_and_needs_no_admin_rights():
    source = SOURCE.read_text(encoding="utf-8")
    assert not re.search(r'ProcessStartInfo\("', source), "a program of that name next to the downloaded installer would be started"
    assert "runas" not in source.lower()
    assert 'level="asInvoker"' in (ROOT / "app.manifest").read_text(encoding="utf-8")


def test_the_build_puts_the_checksum_into_a_copy(tmp_path):
    payload = _write(tmp_path / "p.zip", "payload")
    before = SOURCE.read_bytes()
    text = build_setup_exe.installer_source(SOURCE, payload)
    assert f'ExpectedPayloadSha256 = "{hashlib.sha256(payload.read_bytes()).hexdigest()}"' in text and SOURCE.read_bytes() == before
    with pytest.raises(SystemExit):
        build_setup_exe.installer_source(_write(tmp_path / "other.cs", "class X {}"), payload)
