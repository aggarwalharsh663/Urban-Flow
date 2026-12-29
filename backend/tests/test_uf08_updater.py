# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
UF-08: only a signed and unchanged update is installed, completely or not at all.
The real updater.cs is compiled and called without its window. The keys are made for each test run and thrown away.
No process is closed: that happens in a step which the window hands over, and these tests hand over nothing.
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import release_packaging as rp
import update_packaging as up

CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
pytestmark = pytest.mark.skipif(sys.platform != "win32" or not CSC.is_file(), reason="the updater needs Windows and its C# compiler")

DRIVER = r"""
using System; using System.IO; using UrbanFlowUpdater;
class Driver {
    static int Main(string[] a) {
        if (a[0] == "allowed") { foreach (string p in File.ReadAllLines(a[1])) Console.WriteLine(UpdatePackage.IsAllowedPath(p)); return 0; }
        int files = 0;
        try {
            using (FileStream package = File.Open(a[1], FileMode.Open, FileAccess.Read, FileShare.Read))
                Console.WriteLine("INSTALLED " + UpdatePackage.Apply(package, a[2], a[3] == "-" ? null : File.ReadAllText(a[3]),
                    (pct, name) => { if (pct > 90 && a[0] == "crash" && ++files == 2) System.Diagnostics.Process.GetCurrentProcess().Kill(); },
                    () => Console.WriteLine("CLOSING THE APP")));
            return 0;
        }
        catch (UpdateRejectedException e) { Console.WriteLine("REFUSED " + e.Message); return 1; }
        catch (Exception e) { Console.WriteLine("ERROR " + e.GetType().Name); return 2; }
    }
}"""


@pytest.fixture(autouse=True)
def private_computer(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path_factory.mktemp("appdata")))
    monkeypatch.setattr(rp, "ROOT_DIR", tmp_path_factory.mktemp("root"))
    for name in ("URBAN_FLOW_UPDATE_KEY", "URBAN_FLOW_UPDATE_KEY_FILE", "URBAN_FLOW_DATA_DIR"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def tools(tmp_path_factory):
    folder = tmp_path_factory.mktemp("tools")
    (folder / "Driver.cs").write_text(DRIVER)
    subprocess.run([str(CSC), "/nologo", "/main:Driver", f"/out:{folder / 'driver.exe'}", "/reference:System.IO.Compression.dll",
                    "/reference:System.IO.Compression.FileSystem.dll", str(ROOT / "updater.cs"), str(folder / "Driver.cs")], check=True)
    for name in ("ours", "stranger"):
        (folder / name).mkdir()
        up.keygen(folder / f"{name}.key", folder / name)
    return folder


@pytest.fixture
def key(tools, monkeypatch):
    monkeypatch.setenv("URBAN_FLOW_UPDATE_KEY_FILE", str(tools / "ours.key"))
    return tools / "ours" / up.PUBLIC_KEY


OLD = {"frontend/package.json": '{"version": "1.4.0"}', "backend/main.py": "old main", "backend/ipc_worker.py": "old worker",
       "backend/.env": "user setting", "backend/.urban_flow_token": "user token", "backend/data/reports.json": "user data"}
NEW = {"frontend/package.json": '{"version": "1.5.0"}', "backend/main.py": "new main", "backend/services/added.py": "new file", "updater.exe": "new updater"}


@pytest.fixture
def app(tmp_path):
    for rel, text in OLD.items():
        (tmp_path / "app" / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "app" / rel).write_text(text)
    return tmp_path / "app"


def content(app) -> dict:
    return {p.relative_to(app).as_posix(): p.read_text() for p in app.rglob("*") if p.is_file()}


def payload_of(tmp_path, files=NEW, extra=()) -> Path:
    path = tmp_path / "payload.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, text in files.items():
            z.writestr(rel, text)
        for info, text in extra:
            z.writestr(info, text)
    return path


def package(tmp_path, key, files=NEW, version="1.5.0", extra=()) -> Path:
    output = tmp_path / "update.zip"
    up.pack(payload_of(tmp_path, files, extra), version, output, key.read_text())
    return output


def rebuilt(path: Path, **parts) -> Path:
    """The package again, with some parts exchanged, or left out with None. The signature is not made again."""
    names = {"manifest": up.MANIFEST, "signature": up.SIGNATURE, "payload": up.PAYLOAD}
    with zipfile.ZipFile(path) as z:
        content = {n: z.read(n) for n in z.namelist()}
    for part, value in parts.items():
        name = names.get(part, part)
        content[name] = value(content[name]) if callable(value) else value
    with zipfile.ZipFile(path, "w") as z:
        for name, data in content.items():
            if data is not None:
                z.writestr(name, data)
    return path


def run(tools, package, app, key, mode="apply"):
    result = subprocess.run([str(tools / "driver.exe"), mode, str(package), str(app), str(key)], capture_output=True, text=True)
    return result.returncode, result.stdout


def refused(tools, package, app, key, part):
    before = content(app)
    code, text = run(tools, package, app, key)
    assert code == 1 and text.startswith("REFUSED") and part in text, text
    assert "CLOSING THE APP" not in text, "the running app was closed for a refused update"
    assert content(app) == before, "the installation was changed"
    assert str(app) not in text


# ---- the good case --------------------------------------------------------------------------------------------------------
def test_a_signed_update_is_installed(tools, app, key, tmp_path):
    code, text = run(tools, package(tmp_path, key), app, key)
    assert code == 0 and "INSTALLED 1.5.0" in text
    assert content(app) == {**OLD, **NEW}
    assert not (app / ".urban-flow-update").exists()
    refused(tools, tmp_path / "update.zip", app, key, "already installed")


# ---- who made it, and is it unchanged ------------------------------------------------------------------------------------
def test_unsigned_and_wrongly_signed_updates(tools, app, key, tmp_path, monkeypatch):
    refused(tools, payload_of(tmp_path), app, key, "not signed")  # what the updater accepted before UF-08
    refused(tools, rebuilt(package(tmp_path, key), signature=None), app, key, "not signed")
    refused(tools, rebuilt(package(tmp_path, key), signature=b""), app, key, "signature of the update is not valid")
    refused(tools, rebuilt(package(tmp_path, key), signature=lambda s: bytes([s[0] ^ 1]) + s[1:]), app, key, "signature of the update is not valid")
    refused(tools, package(tmp_path, key), app, "-", "no key to check updates")
    stranger = tools / "stranger" / up.PUBLIC_KEY
    monkeypatch.setenv("URBAN_FLOW_UPDATE_KEY_FILE", str(tools / "stranger.key"))
    refused(tools, package(tmp_path, stranger), app, key, "signature of the update is not valid")
    refused(tools, rebuilt(package(tmp_path, stranger), **{up.PUBLIC_KEY: stranger.read_bytes()}), app, key, "not an Urban Flow update")


def test_a_short_key_is_not_enough(tools, app, key, tmp_path):
    short = tmp_path / "short.xml"
    up._run("$r = New-Object Security.Cryptography.RSACryptoServiceProvider 1024; $r.PersistKeyInCsp = $false; [IO.File]::WriteAllText($env:F, $r.ToXmlString($false))", F=str(short))
    refused(tools, package(tmp_path, key), app, short, "signature of the update is not valid")


def test_changes_after_signing(tools, app, key, tmp_path):
    refused(tools, rebuilt(package(tmp_path, key), manifest=lambda m: m.replace(b"1.5.0", b"1.6.0")), app, key, "signature of the update is not valid")
    refused(tools, rebuilt(package(tmp_path, key), payload=lambda p: p.replace(b"new main", b"bad main")[:-1] + b"x"), app, key, "does not match")
    other = payload_of(tmp_path, {**NEW, "backend/main.py": "something else"}).read_bytes()
    refused(tools, rebuilt(package(tmp_path, key), payload=other), app, key, "does not match")
    refused(tools, rebuilt(package(tmp_path, key), payload=lambda p: p + b"x" * 100000), app, key, "does not match")
    garbage = tmp_path / "garbage.zip"
    garbage.write_bytes(b"<html>404 not found</html>")
    refused(tools, garbage, app, key, "damaged")


def signed(tmp_path, key, manifest: bytes, payload: Path) -> Path:
    """Correctly signed, but with a manifest that our own tool would not write."""
    path = tmp_path / "update.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(up.MANIFEST, manifest)
        z.writestr(up.SIGNATURE, up.sign(manifest, key.read_text()))
        z.write(payload, up.PAYLOAD)
    return path


def test_a_wrong_hash_of_one_file(tools, app, key, tmp_path):
    payload = payload_of(tmp_path)
    good = hashlib.sha256(b"new main").hexdigest().encode()
    manifest = up.manifest_of(payload, "1.5.0").replace(good, b"0" * 64)
    refused(tools, signed(tmp_path, key, manifest, payload), app, key, "does not match")


@pytest.mark.parametrize("version", ["1.4.0", "1.3.9", "0.9.0", "", "2", "1.5", "1.5.0.1", "1.5.0-beta", "01.5.0", "1.5.x", "-1.5.0", "999999.0.0", "1.5.0 "])
def test_old_and_invalid_versions(tools, app, key, tmp_path, version):
    payload = payload_of(tmp_path, {**NEW, "frontend/package.json": json.dumps({"version": version})})
    manifest = up.manifest_of(payload, "1.5.0").replace(b"version 1.5.0", b"version " + version.encode())
    refused(tools, signed(tmp_path, key, manifest, payload), app, key, "ersion")
    if not up.VERSION.fullmatch(version):
        with pytest.raises(up.UpdateError):
            up.manifest_of(payload, version)


def test_the_version_inside_must_be_the_signed_one(tools, app, key, tmp_path):
    refused(tools, package(tmp_path, key, version="1.6.0"), app, key, "version of the update is not valid")


@pytest.mark.parametrize("change", [
    lambda m: m.replace(b"urban-flow-update 1", b"urban-flow-update 2"), lambda m: m.replace(b"\n", b"\r\n"), lambda m: m[:-1], lambda m: b"",
    lambda m: b"\n".join(m.split(b"\n")[:2]) + b"\n", lambda m: m + b"more\n", lambda m: m.replace(b"file ", b"FILE "), lambda m: m + b"\xff\xfe\n",
    lambda m: b"\n".join(x for x in m.split(b"\n") if b"package.json" not in x),
])
def test_invalid_manifests(tools, app, key, tmp_path, change):
    payload = payload_of(tmp_path)
    refused(tools, signed(tmp_path, key, change(up.manifest_of(payload, "1.5.0")), payload), app, key, "description of the update is not valid")


# ---- what is in it -------------------------------------------------------------------------------------------------------
BAD_PATHS = [
    "../evil.py", "backend/../../evil.py", "..\\evil.py", "/evil.py", "C:/evil.py", "C:evil.py", "//server/share/evil.py", "backend/main.py:stream",
    "backend/.env", "backend/.urban_flow_token", ".bridge_token", "backend/data/reports.json", "backend/uploads/a.jpg", "BACKEND/Reports/a.json",
    "backend/REPORT~1/a.json", "backend/python/python.exe", "backend/python/Lib/os.py", "frontend/node_modules/x/index.js", "other/evil.py",
    "backend/evil.exe", "evil.exe", "backend/evil.dll", "backend/evil.pyd", "backend/evil.lnk", "backend/evil.scr", "backend/evil", "backend//evil.py",
    "backend/evil.py.", "backend/evil.py ", "backend./evil.py", "backend/con.py", "backend/aux", "simulator/data/clips/a.json",
]


@pytest.mark.parametrize("path", BAD_PATHS)
def test_unsafe_and_unexpected_files_even_if_they_are_signed(tools, app, key, tmp_path, path):
    payload = payload_of(tmp_path)
    with zipfile.ZipFile(payload, "a") as z:
        info = zipfile.ZipInfo("placeholder")
        info.filename = path  # as it is, zipfile would correct \ and :
        z.writestr(info, "evil")
    manifest = up.manifest_of(payload_of_same(payload), "1.5.0") + f"file {hashlib.sha256(b'evil').hexdigest()} 4 {path}\n".encode()
    refused(tools, signed(tmp_path, key, manifest, payload), app, key, "does not belong in an update")
    assert not list(tmp_path.glob("evil*"))


def payload_of_same(payload: Path) -> Path:
    """The good files of a payload in a file of their own, to write the lines of the manifest."""
    copy = payload.with_name("good.zip")
    with zipfile.ZipFile(copy, "w") as z:
        for rel, text in NEW.items():
            z.writestr(rel, text)
    return copy


def test_entries_that_are_not_in_the_manifest(tools, app, key, tmp_path):
    def special(mode):
        info = zipfile.ZipInfo("backend/link.py")
        info.external_attr = mode << 16
        info.create_system = 3
        return info
    cases = {"link": [(special(stat.S_IFLNK | 0o777), "../../secret")], "device": [(special(stat.S_IFCHR | 0o666), "x")]}
    for extra in cases.values():
        refused(tools, package(tmp_path, key, extra=extra), app, key, "unexpected entry")
    good = payload_of(tmp_path)
    manifest = up.manifest_of(good, "1.5.0")
    for name in ("backend/extra.py", "../evil.py", "backend/folder/", "BACKEND/MAIN.PY"):
        # not mentioned in the manifest, although the hash of the whole payload is the signed one
        payload = payload_of(tmp_path, extra=[(name, "x" if not name.endswith("/") else "")])
        lines = up.manifest_of(payload, "1.5.0").split(b"\n")
        lines = [x for x in lines if not x.endswith(b" " + name.encode())]
        refused(tools, signed(tmp_path, key, b"\n".join(lines), payload), app, key, "unexpected entry")
    with pytest.warns(UserWarning):
        payload = payload_of(tmp_path, extra=[("backend/main.py", "new main")])
    lines = list(dict.fromkeys(up.manifest_of(payload, "1.5.0").split(b"\n")))
    refused(tools, signed(tmp_path, key, b"\n".join(lines), payload), app, key, "unexpected entry")
    payload = payload_of(tmp_path, {k: v for k, v in NEW.items() if k != "updater.exe"})
    head = up.manifest_of(payload, "1.5.0").split(b"\n")[2]
    refused(tools, signed(tmp_path, key, manifest.replace(manifest.split(b"\n")[2], head), payload), app, key, "not complete")


def test_a_link_in_the_installation_is_not_followed(tools, app, key, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(app / "backend" / "services"), str(outside)], check=True, capture_output=True)
    code, text = run(tools, package(tmp_path, key), app, key)
    assert code == 1 and "contains a link" in text
    assert list(outside.iterdir()) == [] and (app / "backend/main.py").read_text() == "old main"


# ---- all or nothing ------------------------------------------------------------------------------------------------------
def test_a_file_in_use_brings_the_old_version_back(tools, app, key, tmp_path):
    files = {**NEW, "backend/ipc_worker.py": "new worker"}
    update = package(tmp_path, key, files)
    before = content(app)
    with (app / "backend/ipc_worker.py").open():  # Windows cannot move a file that a program has open
        code, text = run(tools, update, app, key)
        assert code == 1 and "still there" in text
    assert content(app) == before and not (app / ".urban-flow-update").exists()
    assert run(tools, update, app, key)[0] == 0
    assert content(app) == {**OLD, **files}


def test_an_update_that_was_cut_off_is_undone(tools, app, key, tmp_path):
    before, update = content(app), package(tmp_path, key)
    code, _ = run(tools, update, app, key, "crash")  # the process ends in the middle of the exchange
    assert code != 0 and (app / ".urban-flow-update/journal.txt").is_file() and (app / "backend/main.py").read_text() == "new main"
    garbage = tmp_path / "garbage.zip"
    garbage.write_bytes(b"x")
    assert run(tools, garbage, app, key)[0] == 1  # any start of the updater repairs first
    assert content(app) == before
    assert run(tools, update, app, key)[0] == 0 and content(app) == {**OLD, **NEW}


def test_only_one_updater_at_a_time_and_only_for_an_installation(tools, app, key, tmp_path):
    update = package(tmp_path, key)
    import msvcrt
    lock = app / ".urban-flow-update.lock"
    with lock.open("w") as held:
        msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
        # Python shares the file for reading and writing; the updater wants it for itself
        code, text = run(tools, update, app, key)
        assert code == 1 and "already running" in text
    lock.unlink()
    empty = tmp_path / "empty"
    empty.mkdir()
    refused(tools, update, empty, key, "not installed here")


# ---- making packages --------------------------------------------------------------------------------------------------------
def test_the_real_project_makes_an_update_that_the_real_updater_installs(tools, app, key, tmp_path, monkeypatch):
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    project = tmp_path / "project"
    files, _ = rp.select_release(ROOT, report=lambda text: None)
    listing = tmp_path / "list.txt"
    wanted = [rel for rel in files if up.updatable(rel)]
    listing.write_text("\n".join(wanted), encoding="utf-8")
    answers = subprocess.run([str(tools / "driver.exe"), "allowed", str(listing)], capture_output=True, text=True).stdout.split()
    assert [rel for rel, ok in zip(wanted, answers, strict=True) if ok != "True"] == []
    for rel, path in files.items():  # small stand-ins for models and pictures
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_bytes(path.read_bytes() if path.stat().st_size < 100_000 else b"large file")
    version = json.loads((project / up.VERSION_FILE).read_text(encoding="utf-8"))["version"]
    text = (project / up.VERSION_FILE).read_text(encoding="utf-8").replace(f'"version": "{version}"', '"version": "7.0.1"')
    (project / up.VERSION_FILE).write_text(text, encoding="utf-8")
    (project / up.PUBLIC_KEY).write_bytes(key.read_bytes())
    output = tmp_path / "UrbanFlow-Update.zip"
    assert up.build(output, project) == "7.0.1"
    code, answer = run(tools, output, app, key)
    assert code == 0, answer
    assert (app / "backend/main.py").read_bytes() == (ROOT / "backend/main.py").read_bytes()
    assert (app / "backend/.env").read_text() == "user setting"


def test_no_key_no_update(tools, key, tmp_path, monkeypatch):
    public = key.read_text()
    monkeypatch.setenv("URBAN_FLOW_UPDATE_KEY_FILE", str(tools / "stranger.key"))
    with pytest.raises(up.UpdateError, match="could not be used"):
        up.sign(b"x", public)
    monkeypatch.setenv("URBAN_FLOW_UPDATE_KEY", public)  # only the public half
    with pytest.raises(up.UpdateError):
        up.sign(b"x", public)
    monkeypatch.delenv("URBAN_FLOW_UPDATE_KEY")
    monkeypatch.delenv("URBAN_FLOW_UPDATE_KEY_FILE")
    with pytest.raises(up.UpdateError, match="An unsigned update is never made"):
        up.sign(b"x", public)
    result = subprocess.run([sys.executable, "-B", str(ROOT / "update_packaging.py"), "build", str(tmp_path / "u.zip")], capture_output=True, text=True)
    assert result.returncode == 1 and not (tmp_path / "u.zip").exists()


def test_the_private_key_stays_out_of_the_project_and_of_packages(tools, tmp_path, monkeypatch):
    private = (tools / "ours.key").read_text()
    assert "<D>" in private and "<D>" not in (tools / "ours" / up.PUBLIC_KEY).read_text()
    rights = subprocess.run(["icacls", str(tools / "ours.key")], capture_output=True, text=True).stdout
    assert rights.count(":(") == 1 and os.environ["USERNAME"].lower() in rights.lower()
    for target, root, part in ((tmp_path / "in.key", tmp_path, "outside"), (tools / "ours.key", tmp_path, "already exists"), (tools / "x.txt", tmp_path, ".key")):
        with pytest.raises(up.UpdateError, match=re.escape(part)):
            up.keygen(target, root)
    from io import BytesIO
    assert rp.scan("backend/settings.py", BytesIO(private.encode()))[0] == ["private key"]
    assert rp.scan("update.xml", BytesIO((tools / "ours" / up.PUBLIC_KEY).read_bytes()))[0] == []
    assert rp.credential_name("urban-flow-update.key") and not rp.approved("update_packaging.py")
    if (ROOT / ".git").exists():
        for rel in rp._tracked(ROOT):
            if (ROOT / rel).suffix in {".xml", ".cs", ".py", ".md", ".yml"} and (ROOT / rel).is_file():
                assert not re.search(rb"<RSAKeyValue>.{0,4000}<D>[A-Za-z0-9+/=]{40}", (ROOT / rel).read_bytes(), re.S), rel


def test_no_way_around_the_check():
    source = (ROOT / "updater.cs").read_text(encoding="utf-8")
    assert "--test-extract" not in source and source.count("Program.ExtractArchiveSafely(") == 1
    assert source.count("new ZipArchive(") == 2 and source.index("VerifySignature(text") < source.index("Program.ExtractArchiveSafely(")
    batch = (ROOT / "Apply-Update.bat").read_text(encoding="utf-8")
    assert not re.search(r"(?im)^\s*(copy|xcopy|robocopy|move)\b", batch) and r'"%TARGET_DIR%\updater.exe" "%PACKAGE%"' in batch
