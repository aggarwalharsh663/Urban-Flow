# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
UF-04: no secret may enter a release package, and nothing the app needs may be missing.

All packages are built from throwaway folders with made-up secrets. Needs only Python and pytest:
  python -m pytest backend/tests/test_uf04_release_packaging.py --noconftest
"""
import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import types
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import build_setup_exe
import make_standalone_zip
import release_packaging as rp
from release_packaging import ReleaseBlocked

# Made-up values, put together here so that scanners of this repository do not report them
API_KEY = "AK" + "IA" + "Q7RZ3XW9KD2MPL5T"
PASSWORD = "Tr0ub4dor" + "&3xyz"
PRIVATE_KEY = "-----BEGIN " + "PRIVATE KEY-----\n" + "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC" * 6 + "\n-----END " + "PRIVATE KEY-----\n"
TOKEN = "u7Hq2LmZ9sXcV4bN1kRtY6wPeD3gFjA8oQiUhT5zKxM"


@pytest.fixture(autouse=True)
def private_computer(tmp_path_factory, monkeypatch):
    """The tests must not see the real credentials of this computer."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path_factory.mktemp("appdata")))
    monkeypatch.delenv("URBAN_FLOW_DATA_DIR", raising=False)
    monkeypatch.setattr(rp, "ROOT_DIR", Path(os.environ["LOCALAPPDATA"]))


def put(base: Path, rel: str, content="ok") -> Path:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return path


@pytest.fixture
def project(tmp_path):
    base = tmp_path / "project"
    for rel in rp.REQUIRED:
        put(base, rel, f"content of {rel}")
    return base


@pytest.fixture
def installed(tmp_path):
    base = tmp_path / "installed"
    put(base, "backend/python/python.exe", b"MZ runtime")
    put(base, "backend/yolov8s.pt", b"PK model")
    return base


def package(project, tmp_path, source=None, strict=False) -> Path:
    output = tmp_path / "out" / "payload.zip"
    output.parent.mkdir(exist_ok=True)
    build_setup_exe.build_payload(output, project, source or project, strict)
    return output


def names(archive) -> set[str]:
    with zipfile.ZipFile(archive) as z:
        return set(z.namelist())


def blocked(project, tmp_path, *parts, source=None):
    with pytest.raises(ReleaseBlocked) as caught:
        package(project, tmp_path, source)
    for part in parts:
        assert part in str(caught.value)
    assert list((tmp_path / "out").iterdir()) == [], "a blocked build left a file"
    return str(caught.value)


# ---- names -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("rel", [
    ".env", ".env.local", ".bridge_token", "key.pem", "cert.pfx",
    "backend/.bridge_token", "simulator/.bridge_token", "backend/services/.env", "backend/services/a/b/c/.env.production",
    "simulator/web/js/key.pem", "frontend/public/cert.pfx", "frontend/electron/signing.p12", "vit_sim/assets/id_rsa",
    "frontend/dist/client/.env", "frontend/.npmrc", "backend/key.pem.bak", "backend/prod.env", "backend/KEY.PEM",
    "backend/.ENV", "backend/python/Lib/site-packages/x/server.key", "backend/python/.env", "_backup/backend/.env",
    "notes/passwords.txt", "backend/service-account-prod.json", "backend/.env.example.local",
])
@pytest.mark.parametrize("where", ["project", "installed"])
def test_a_credential_file_stops_the_build(project, installed, tmp_path, rel, where):
    put({"project": project, "installed": installed}[where], rel, PASSWORD)
    message = blocked(project, tmp_path, rel, source=installed)
    assert PASSWORD not in message


@pytest.mark.parametrize("name", [
    "%2eenv", "key%2epem", "key%252epem", "\uff0eenv", "key.\uff50\uff45\uff4d", "key\u200b.pem", "\u202egnp.key", "schl\u00fcssel.key",
])
def test_encoded_and_unusual_names(project, tmp_path, name):
    try:
        put(project, f"simulator/web/{name}", PASSWORD)
    except OSError:
        pytest.skip("this system cannot store the name")
    message = blocked(project, tmp_path)
    assert "simulator/web/" in message and message.isascii()


def test_harmless_unusual_names_are_packaged(project, tmp_path):
    kept = {"vit_sim/assets/stra\u00dfe 100%25.png", "frontend/dist/client/assets/\u0938\u0921\u0915.jpg", "simulator/web/js/keyboard.js"}
    for rel in kept:
        put(project, rel)
    assert kept <= names(package(project, tmp_path))


@pytest.mark.parametrize("rel", sorted(rp.LOCAL_STATE))
def test_local_settings_stay_out(project, installed, tmp_path, rel, capsys):
    """The app keeps these files here, so a developer can still build. They are reported, never packaged."""
    put(project, rel, f"API_KEY={API_KEY}")
    put(installed, rel, f"API_KEY={API_KEY}")
    archive = package(project, tmp_path, installed)
    assert rel not in names(archive)
    with zipfile.ZipFile(archive) as z:
        assert all(API_KEY.encode() not in z.read(n) for n in z.namelist())
    output = capsys.readouterr().out
    assert rel in output and API_KEY not in output
    with pytest.raises(ReleaseBlocked, match="strict"):  # CI: a clean checkout has none of them
        package(project, tmp_path, installed, strict=True)


def test_everything_else_stays_out(project, tmp_path):
    other = [
        "backend/uploads/road.mp4", "backend/reports/r.json", "backend/data/rate.sqlite3", "backend/logs/backend-errors.log",
        "backend/__pycache__/main.cpython-313.pyc", "backend/tests/test_x.py", "frontend/electron/electron.log",
        "frontend/node_modules/x/index.js", ".git/config", "install.log", "Claude outputs/a.txt", "old.zip",
        "backend/services/notes.docx", "backend/my-settings.json", "frontend/public/.hidden.png", "simulator/data/clips/c/n.json",
    ]
    for rel in other:
        put(project, rel)
    found = names(package(project, tmp_path))
    assert not found & set(other)
    assert found == {*rp.REQUIRED, rp.MANIFEST_NAME}


# ---- contents --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("rel, content", [
    ("backend/settings.py", f'API_KEY = "{API_KEY}"'),
    ("backend/settings.py", f'db_password: str = "{PASSWORD}"'),
    ("backend/settings.py", f'connect(password="{"open" + "sesame"}")'),
    ("backend/settings.py", f'URL = "postgres://admin:{PASSWORD}@db.local/x"'),
    ("backend/services/a.py", PRIVATE_KEY),
    ("frontend/src/key.ts", "const k = " + json.dumps(PRIVATE_KEY)),
    ("frontend/dist/client/assets/index-1.js", f'var e={{apiKey:"{TOKEN}"}};'),
    ("backend/.env.example", f"URBAN_FLOW_API_TOKEN={TOKEN}"),
    ("start.bat", f'set "BRIDGE_TOKEN={TOKEN}"'),
    ("simulator/data/config.json", json.dumps({"api_key": TOKEN})),
    ("backend/settings.py", f'API_KEY = "{API_KEY}"'.encode("utf-16")),
    ("backend/settings.py", f'secret = "{PASSWORD}"'.encode("utf-16-le")),
    ("backend/python/Lib/site-packages/x/data.bin", b"\0" * 5_000_000 + API_KEY.encode() + b"\0" * 9),
    ("backend/yolov8n.pt", b"\1" * (rp._CHUNK - 9) + PRIVATE_KEY.encode()),  # across the border of two reads
    ("frontend/public/logo.png", b"\x30\x82\x0a" + bytes.fromhex("2a864886f70d010c0a0102")),  # a renamed .pfx
])
def test_a_secret_inside_an_allowed_file_stops_the_build(project, tmp_path, rel, content):
    put(project, rel, content)
    message = blocked(project, tmp_path, rel, "contains a")
    for value in (API_KEY, PASSWORD, TOKEN, "MIIEvQ"):
        assert value not in message


@pytest.mark.parametrize("rel, content", [
    ("backend/.env.example", "URBAN_FLOW_API_TOKEN=\n# API_KEY=your-key-here\nPASSWORD=<password>\nSECRET=changeme\n"),
    ("backend/settings.py", 'token = os.getenv("API_TOKEN")\npassword = password or ""\nif password == "abcdef1": pass\n'),
    ("backend/settings.py", 'HEADER = {"api_key": "X-Api-Key"}\nPEM = "-----BEGIN PRIVATE KEY-----"\n'),
    ("frontend/src/login.tsx", '<input type="password" /> const t = { password: "Password", secret: `${value}` };'),
    ("README.md", "Open http://127.0.0.1:8000 and set the password: see SECURITY.md"),
])
def test_placeholders_and_normal_code_are_no_secrets(project, tmp_path, rel, content):
    put(project, rel, content)
    assert rel in names(package(project, tmp_path))


@pytest.mark.parametrize("hide", [lambda v: v.encode(), lambda v: v.encode("utf-16-le"), lambda v: rp.base64.b64encode(v.encode())])
def test_the_real_credentials_of_this_computer_are_searched_everywhere(project, tmp_path, hide):
    """For example a value from .env.local that the frontend build wrote into a script."""
    value = "plain-words-only"  # nothing a general rule would notice
    put(project, "frontend/.env.local", f"VITE_SOME_SECRET={value}\n")
    put(project, "frontend/dist/client/assets/index-1.js", b"x(" + hide(value) + b")")
    assert value not in blocked(project, tmp_path, "index-1.js: contains a credential of this computer")


def test_the_bridge_token_of_this_computer_is_known(project, tmp_path):
    put(Path(os.environ["LOCALAPPDATA"]), "UrbanFlow/.bridge_token", TOKEN)
    put(project, "simulator/web/js/app.js", f"connect('{TOKEN}')")
    assert TOKEN not in blocked(project, tmp_path, "app.js: contains a credential of this computer")


# ---- links and paths -------------------------------------------------------------------------------------------
def link(target: Path, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        if not target.is_dir():
            pytest.skip("file links need extra rights on this computer")
        import _winapi
        _winapi.CreateJunction(str(target), str(path))


@pytest.mark.parametrize("rel", ["simulator/web/more", "backend/python/Lib/more", "unlisted", "backend/uploads"])
def test_a_folder_link_is_refused(project, tmp_path, rel):
    put(tmp_path, "private/diary.js", "private")
    link(tmp_path / "private", project / rel)
    blocked(project, tmp_path, f"{rel}: links are not allowed")


def test_a_file_link_is_refused(project, tmp_path):
    link(put(tmp_path, "private/diary.js"), project / "simulator/web/js/diary.js")
    blocked(project, tmp_path, "diary.js: links are not allowed")


def test_a_link_made_after_collecting_is_refused(project, tmp_path):
    put(project, "simulator/web/more/a.js")
    files, origin = rp.select_release(project)
    os.rename(project / "simulator/web/more", tmp_path / "more")
    link(tmp_path / "more", project / "simulator/web/more")
    with pytest.raises(ReleaseBlocked, match="leaves the approved folder"):
        rp.build_archive(tmp_path / "x.zip", files, origin)
    assert not (tmp_path / "x.zip").exists() and not (tmp_path / "x.zip.partial").exists()


@pytest.mark.parametrize("rel", [
    "../backend/main.py", "backend/../../main.py", "/backend/main.py", "C:/backend/main.py", "backend\\main.py",
    "backend//main.py", "./launch_app.py", "backend/main.py.", "backend/main.py:hidden", "backend/aux.py", "",
])
def test_path_traversal(project, tmp_path, rel):
    assert not rp.approved(rel)
    files, origin = rp.select_release(project)
    files[rel], origin[rel] = project / "launch_app.py", project
    with pytest.raises(ReleaseBlocked):
        rp.build_archive(tmp_path / "x.zip", files, origin)
    assert not (tmp_path / "x.zip").exists()


# ---- the final check of an archive -------------------------------------------------------------------------------
def rewrite(archive: Path, change) -> Path:
    """Copy an archive and let `change` add to it or alter it, like an attacker or an old build script."""
    with zipfile.ZipFile(archive) as z:
        content = {n: z.read(n) for n in z.namelist()}
    result = archive.with_name("changed.zip")
    with zipfile.ZipFile(result, "w") as z:
        extra = change(content) or []
        for name, data in [*content.items(), *extra]:
            z.writestr(name, data)
    return result


def evil_link(_):
    info = zipfile.ZipInfo("simulator/web/js/x.js")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return [(info, "../../../secret")]


@pytest.mark.filterwarnings("ignore:Duplicate name")
@pytest.mark.parametrize("change, part", [
    (lambda c: c.update({"backend/.env": b"x"}), "environment|configuration"),
    (lambda c: c.update({"../evil.py": b"x"}), "unsafe path"),
    (lambda c: c.update({"C:/evil.py": b"x"}), "unsafe path"),
    (lambda c: c.update({"backend/extra.py": b"x"}), "differs from the manifest"),
    (lambda c: c.update({"backend/main.py": b"x"}), "differs from the manifest"),
    (lambda c: c.pop("run_web.py") and None, "not in the archive"),
    (lambda c: c.pop(rp.MANIFEST_NAME) and None, "no valid"),
    (lambda c: c.update({rp.MANIFEST_NAME: b'{"format":1,"file_count":5,"files":[]}'}), "no valid"),
    (lambda c: [("backend/MAIN.py", b"x")], "twice"),
    (lambda c: [("backend/main.py", c["backend/main.py"])], "twice"),
    (evil_link, "link in the archive"),
])
def test_a_changed_archive_is_refused(project, tmp_path, change, part):
    archive = package(project, tmp_path)
    rp.verify_archive(archive)
    with pytest.raises(ReleaseBlocked, match=part):
        rp.verify_archive(rewrite(archive, change))


def test_a_damaged_archive_is_refused(project, tmp_path):
    archive = package(project, tmp_path)
    archive.write_bytes(archive.read_bytes()[:-200])
    with pytest.raises(ReleaseBlocked):
        rp.verify_archive(archive)


def test_the_manifest_is_accurate(project, installed, tmp_path):
    archive = package(project, tmp_path, installed)
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read(rp.MANIFEST_NAME))
        listed = {f["path"]: f for f in manifest["files"]}
        assert set(listed) == set(z.namelist()) - {rp.MANIFEST_NAME} and manifest["file_count"] == len(listed)
        for name, entry in listed.items():
            data = z.read(name)
            assert (entry["size"], entry["sha256"]) == (len(data), hashlib.sha256(data).hexdigest())
        assert archive.with_name("payload.manifest.json").read_bytes() == z.read(rp.MANIFEST_NAME)


def test_a_blocked_build_keeps_the_last_good_archive(project, tmp_path):
    archive = package(project, tmp_path)
    before = archive.read_bytes()
    put(project, "backend/settings.py", f'API_KEY = "{API_KEY}"')
    with pytest.raises(ReleaseBlocked):
        package(project, tmp_path)
    assert archive.read_bytes() == before


# ---- what a release needs ----------------------------------------------------------------------------------------
def test_bundled_python_and_models_come_from_the_installation(project, installed, tmp_path):
    kept = {
        "backend/python/Lib/venv/__init__.py", "backend/python/Lib/secrets.py", "backend/python/Lib/token.py",
        "backend/python/Lib/site-packages/google/credentials.py", "backend/python/Lib/site-packages/certifi/cacert.pem",
        "backend/python/DLLs/libssl-3.dll", "backend/yolov8s.pt", "Urban Flow.exe",
    }
    for rel in kept:
        put(installed, rel)
    put(installed, "backend/python/Lib/test/certdata/keycert.pem", PRIVATE_KEY)
    put(installed, "backend/old_feature.py")
    put(installed, "backend/main.py", "old version")
    archive = package(project, tmp_path, installed)
    found = names(archive)
    assert kept <= found and "backend/python/python.exe" in found
    assert not any("Lib/test/" in n for n in found) and "backend/old_feature.py" not in found
    with zipfile.ZipFile(archive) as z:
        assert z.read("backend/main.py") == b"content of backend/main.py"


@pytest.mark.parametrize("rel", ["backend/main.py", "backend/yolov8n.pt", "simulator/web/vendor/three.min.js"])
def test_a_missing_part_stops_the_build(project, tmp_path, rel):
    (project / rel).unlink()
    blocked(project, tmp_path, f"{rel}: required file is missing")


def test_the_real_project_is_complete_and_clean(monkeypatch):
    """Fails when a new kind of file is neither released nor listed as development-only."""
    monkeypatch.setattr(rp, "ROOT_DIR", ROOT)
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    rp.check(ROOT, report=lambda text: None)
    files, _ = rp.select_release(ROOT, report=lambda text: None)
    tracked = set(rp._tracked(ROOT))
    old_builds = set(rp.collect(ROOT).old_builds)  # no page loads them, see test_uf21_documentation.py
    for folder in ("frontend/dist/client/", "frontend/electron/", "frontend/public/", "vit_sim/", "backend/services/", "simulator/web/"):
        expected = {t for t in tracked if t.startswith(folder) and (ROOT / t).exists()} - old_builds
        assert expected and expected <= set(files), folder
    assert {t for t in tracked if t.endswith((".pt", ".torchscript"))} <= set(files)


# ---- the build scripts -------------------------------------------------------------------------------------------
@pytest.fixture
def builder(project, installed, tmp_path, monkeypatch):
    """build_setup_exe.main() with the compiler replaced: it records what would be put into the installer."""
    compiled = []

    def run(command, **_):
        if "csc" in str(command[0]):
            compiled.append(next(c for c in command if c.startswith("/resource:")))
            Path(next(c for c in command if c.startswith("/out:"))[5:]).write_bytes(b"MZ")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(build_setup_exe, "subprocess", types.SimpleNamespace(run=run))
    monkeypatch.setattr(build_setup_exe, "WORK_DIR", project)
    monkeypatch.setattr(build_setup_exe, "SOURCE_DIR", installed)
    monkeypatch.setattr(build_setup_exe, "OUT_EXE", tmp_path / "Setup.exe")
    monkeypatch.setattr(sys, "argv", ["build_setup_exe.py", "--rebuild-zip"])
    return compiled


def test_the_original_attack(builder, project, installed, tmp_path):
    for base, rel in ((installed, "backend/.env"), (installed, "frontend/.env.local"), (project, "key.pem"),
                      (installed, "cert.pfx"), (project, ".bridge_token")):
        put(base, rel, PASSWORD)
    with pytest.raises(ReleaseBlocked) as caught:
        build_setup_exe.main()
    assert all(n in str(caught.value) for n in ("key.pem", "cert.pfx", ".bridge_token"))
    assert not builder and not (project / "urban_flow_payload.zip").exists() and not (tmp_path / "Setup.exe").exists()


def test_a_clean_project_still_gives_an_installer(builder, project, tmp_path):
    put(project, "setup_form.cs", 'ExpectedPayloadSha256 = ""')  # the checksum is written into a copy (UF-16)
    build_setup_exe.main()
    assert len(builder) == 1 and (tmp_path / "Setup.exe").is_file()
    assert "backend/python/python.exe" in names(project / "urban_flow_payload.zip")


def test_an_old_payload_is_not_reused_unchecked(builder, project, tmp_path, monkeypatch):
    """Before UF-04 a payload of more than 100 MB went into the installer without a look at it."""
    monkeypatch.setattr(sys, "argv", ["build_setup_exe.py"])
    with zipfile.ZipFile(project / "urban_flow_payload.zip", "w") as z:
        z.writestr("backend/.env", PASSWORD)
        z.writestr("big.bin", bytes(101 * 1024 * 1024))
    with pytest.raises(ReleaseBlocked):
        build_setup_exe.main()
    assert not builder and not (tmp_path / "Setup.exe").exists()


def test_the_standalone_zip(project, installed, tmp_path):
    payload, output = package(project, tmp_path, installed), tmp_path / "standalone.zip"
    put(project, "launch_app.py", "newer")
    put(project, "frontend/electron/new-part.cjs")
    make_standalone_zip.build(payload, output, project)
    found = names(output)
    assert {f"Urban-Flow/{n}" for n in names(payload)} | {"Urban-Flow/frontend/electron/new-part.cjs"} == found
    with zipfile.ZipFile(output) as z:
        assert z.read("Urban-Flow/launch_app.py") == b"newer"
    rp.verify_archive(output, "Urban-Flow/")
    bad = rewrite(payload, lambda c: c.update({"key.pem": b"x"}))
    with pytest.raises(ReleaseBlocked):
        make_standalone_zip.build(bad, tmp_path / "bad.zip", project)
    put(project, "key.pem")  # in the project folder, not in the payload
    with pytest.raises(ReleaseBlocked, match="key.pem"):
        make_standalone_zip.build(payload, tmp_path / "bad.zip", project)
    assert not (tmp_path / "bad.zip").exists()


def test_the_copy_to_the_desktop(project, tmp_path):
    put(project, "backend/.env", PASSWORD)
    rp.stage(tmp_path / "copy", project)
    copied = {p.relative_to(tmp_path / "copy").as_posix() for p in (tmp_path / "copy").rglob("*") if p.is_file()}
    assert copied == {*rp.REQUIRED, rp.MANIFEST_NAME}
    put(project, "backend/settings.py", PRIVATE_KEY)
    with pytest.raises(ReleaseBlocked):
        rp.stage(tmp_path / "second", project)
    assert not (tmp_path / "second").exists()


def test_command_line_exit_code_and_silence_about_values(tmp_path):
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("backend/.env", PASSWORD)
    result = subprocess.run([sys.executable, str(ROOT / "release_packaging.py"), "verify", str(archive)], capture_output=True, text=True)
    assert result.returncode == 1 and "Release blocked" in result.stderr
    assert PASSWORD not in result.stdout + result.stderr


def test_ci_runs_the_checks():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    release = (ROOT / ".github/workflows/build-windows.yml").read_text(encoding="utf-8")
    assert "release_packaging.py check --strict" in ci and "test_uf04_release_packaging.py" in ci
    check, build, verify, upload = (release.index(t) for t in (
        "release_packaging.py check --strict", "build_setup_exe.py --rebuild-zip --strict",
        "release_packaging.py verify Urban-Flow", "upload-artifact"))
    assert check < build < verify < upload
