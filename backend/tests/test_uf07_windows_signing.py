# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
UF-07: Windows signing. No certificate is made for these tests. They use programs that are really signed by their
publishers (the Python of python.org, Microsoft Edge), damaged copies of them, and programs compiled here.
What they cannot test: signing with the real certificate of the company.
"""
import base64
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import build_setup_exe
import make_standalone_zip
import release_packaging as rp
import windows_signing as ws
from windows_signing import SigningError

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows signatures exist only on Windows")
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
SECRET = "Zq7-" + "only-for-this-test-81x"


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path_factory):
    for name in ("PUBLISHER", "THUMBPRINT", "PFX_BASE64", "PFX_PASSWORD", "TIMESTAMP_URL"):
        monkeypatch.delenv(f"URBAN_FLOW_SIGN_{name}", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path_factory.mktemp("appdata")))
    monkeypatch.setattr(rp, "ROOT_DIR", tmp_path_factory.mktemp("root"))


@pytest.fixture(scope="session")
def signed():
    """A program with a valid, timestamped signature from a public certificate authority."""
    if sys.platform != "win32":
        pytest.skip("needs Windows")
    candidates = [Path(sys.base_prefix) / "python.exe", *Path(r"C:\Program Files (x86)\Microsoft\Edge\Application").glob("*/msedge.dll")]
    for path in candidates:
        if path.is_file():
            found = ws.inspect([path])[0]
            if found["status"] == "Valid" and found["public_ca"] and found["timestamped"]:
                return path, found["signer"]
    pytest.skip("no program with a public signature on this computer")


@pytest.fixture(scope="session")
def unsigned(tmp_path_factory):
    if not CSC.is_file():
        pytest.skip("needs the C# compiler of Windows")
    folder = tmp_path_factory.mktemp("unsigned")
    (folder / "a.cs").write_text("class A { static void Main() {} }")
    subprocess.run([str(CSC), "/nologo", f"/out:{folder / 'a.exe'}", str(folder / "a.cs")], check=True)
    return folder / "a.exe"


@pytest.fixture
def tampered(signed, tmp_path):
    data = bytearray(signed[0].read_bytes())
    data[len(data) // 2] ^= 0xFF
    path = tmp_path / "tampered.exe"
    path.write_bytes(data)
    return path


def archive(path: Path, files: dict, prefix="") -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, source in files.items():
            z.write(source, prefix + name)
    return path


# ---- settings: a production build without them stops ----------------------------------------------------------------
@pytest.mark.parametrize("env, part", [
    ({}, "no certificate"),
    ({}, "URBAN_FLOW_SIGN_PUBLISHER is not set"),
    ({"PUBLISHER": "X", "PFX_BASE64": "AAAA"}, "no certificate"),
    ({"PUBLISHER": "X", "THUMBPRINT": "12"}, "40 hexadecimal"),
    ({"PUBLISHER": "X", "THUMBPRINT": "A" * 40, "PFX_BASE64": "AAAA"}, "not both"),
    ({"PUBLISHER": "X", "THUMBPRINT": "A" * 40, "TIMESTAMP_URL": "ftp://x"}, "http or https"),
])
def test_incomplete_settings(env, part):
    with pytest.raises(SigningError, match=part):
        ws.load_settings({f"URBAN_FLOW_SIGN_{k}": v for k, v in env.items()})


def test_missing_signtool(tmp_path):
    with pytest.raises(SigningError, match="signtool.exe was not found"):
        ws.load_settings({"URBAN_FLOW_SIGNTOOL": str(tmp_path / "no.exe")})


@pytest.mark.parametrize("script", ["build_setup_exe.py", "make_standalone_zip.py"])
def test_production_without_certificate_stops_and_makes_nothing(script, tmp_path):
    out = tmp_path / ("out.exe" if "setup" in script else "out.zip")
    payload = archive(tmp_path / "payload.zip", {})
    extra = [f"--source={tmp_path}"] if "setup" in script else ["--payload", str(payload)]
    result = subprocess.run([sys.executable, "-B", str(ROOT / script), "--production", f"--out={out}", *extra], capture_output=True, text=True)
    assert result.returncode == 1 and re.search("cannot be signed|cannot be checked", result.stderr)
    assert "SUCCESS" not in result.stdout and not out.exists() and not ws.report_path(out).exists()


# ---- checking real signatures ---------------------------------------------------------------------------------------
@windows
def test_a_real_signature_is_accepted_only_for_its_publisher(signed):
    if ws.find_signtool() is None:
        pytest.skip("needs signtool.exe of the Windows SDK")
    path, publisher = signed
    record, = ws.verify([path], publisher)
    assert record["status"] == "Valid" and record["signer"] == publisher and len(record["sha256"]) == 64
    with pytest.raises(SigningError, match="expected \"Somebody Else\""):
        ws.verify([path], "Somebody Else")
    with pytest.raises(SigningError, match="publisher cannot be checked"):
        ws.verify([path], "")


@windows
def test_unsigned_and_changed_programs_are_refused(unsigned, tampered, signed, tmp_path):
    with pytest.raises(SigningError, match="a.exe: not signed"):
        ws.verify([unsigned], signed[1])
    with pytest.raises(SigningError, match="tampered.exe: signature not valid \\(HashMismatch\\)"):
        ws.verify([tampered], signed[1])
    with pytest.raises(SigningError, match="missing"):
        ws.verify([tmp_path / "gone.exe"], signed[1])


@pytest.mark.parametrize("change, part", [
    ({"public_ca": False}, "public certificate authority"),  # self-signed, but trusted on the build computer
    ({"timestamped": False}, "timestamp"), ({"signer": "Other"}, "expected"), ({"status": "UnknownError"}, "not valid"),
    ({}, "signtool.exe is needed"),
])
def test_every_condition_counts(change, part):
    found = {"path": "x", "status": "Valid", "signer": "Me", "thumbprint": "", "public_ca": True, "timestamped": True, **change}
    assert part in " ".join(ws.own_problems("x.exe", found, "Me", None))


@pytest.mark.parametrize("code, output, ok", [
    (0, "Hash of file (sha256): AA", True), (0, "Hash of file (sha1): AA\nHash of file (sha256): AA", False),
    (0, "", False), (2, "Hash of file (sha256): AA", False), (1, "", False),
])
def test_signtool_is_a_second_opinion(monkeypatch, code, output, ok):
    monkeypatch.setattr(ws.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, code, output, ""))
    found = {"path": "x", "status": "Valid", "signer": "Me", "thumbprint": "", "public_ca": True, "timestamped": True}
    assert (ws.own_problems("x.exe", found, "Me", Path("signtool.exe")) == []) is ok


@windows
def test_finished_zip_files(signed, unsigned, tampered, tmp_path, capsys):
    if ws.find_signtool() is None:
        pytest.skip("needs signtool.exe of the Windows SDK")
    path, publisher = signed
    good = {name: path for name in ws.OWN_BINARIES}
    records = ws.verify([archive(tmp_path / "good.zip", {**good, "backend/python/x.pyd": unsigned}, "Urban-Flow/")], publisher, "Urban-Flow/")
    assert len(records) == 2 and "1 unsigned files of other publishers" in capsys.readouterr().out
    for files, part in (({**good, "updater.exe": unsigned}, "updater.exe: not signed"), ({"updater.exe": path}, "Urban Flow.exe: expected file is missing"),
                        ({}, "missing"), ({**good, "backend/python/x.dll": tampered}, "bad signature")):
        with pytest.raises(SigningError, match=part):
            ws.verify([archive(tmp_path / "bad.zip", files)], publisher)


# ---- signing --------------------------------------------------------------------------------------------------------
def test_the_signtool_command_and_its_failures(monkeypatch, tmp_path):
    monkeypatch.setenv("URBAN_FLOW_SIGN_PFX_PASSWORD", SECRET)
    calls = []

    def run(code):
        def fake(command, **options):
            calls.append((command, options))
            return subprocess.CompletedProcess(command, code, "", "problem")
        return fake
    settings = ws.Settings("Me", Path("signtool.exe"), ws.TIMESTAMP_URL, "A" * 40)
    monkeypatch.setattr(ws, "inspect", lambda paths: [{"path": "x", "status": "NotSigned"}])
    for code, part in ((1, "exit code 1"), (2, "exit code 2"), (0, "not signed")):  # 0: signtool claims success, the file says no
        monkeypatch.setattr(ws.subprocess, "run", run(code))
        with pytest.raises(SigningError, match=part):
            ws.sign([tmp_path / "x.exe"], settings)
    command, options = calls[0]
    text = " ".join(command)
    assert "/fd SHA256" in text and "/td SHA256" in text and f"/tr {ws.TIMESTAMP_URL}" in text and "/sha1 " + "A" * 40 in text
    assert SECRET not in text and "URBAN_FLOW_SIGN_PFX_PASSWORD" not in options["env"]


@windows
def test_a_missing_certificate_and_a_wrong_pfx_fail_safely(unsigned, monkeypatch, tmp_path):
    if ws.find_signtool() is None:
        pytest.skip("needs signtool.exe of the Windows SDK")
    before = unsigned.read_bytes()
    monkeypatch.setenv("URBAN_FLOW_SIGN_PUBLISHER", "Me")
    monkeypatch.setenv("URBAN_FLOW_SIGN_THUMBPRINT", "0" * 40)
    with pytest.raises(SigningError, match="signtool could not sign"):
        ws.sign([unsigned], ws.load_settings())
    monkeypatch.delenv("URBAN_FLOW_SIGN_THUMBPRINT")
    monkeypatch.setenv("URBAN_FLOW_SIGN_PFX_BASE64", base64.b64encode(SECRET.encode() * 3).decode())
    monkeypatch.setenv("URBAN_FLOW_SIGN_PFX_PASSWORD", SECRET)
    with pytest.raises(SigningError) as caught:
        ws.sign([unsigned], ws.load_settings())
    assert "could not be opened" in str(caught.value) and SECRET not in str(caught.value) and caught.value.__suppress_context__
    assert unsigned.read_bytes() == before


# ---- the build scripts ---------------------------------------------------------------------------------------------
@pytest.fixture
def project(tmp_path, unsigned):
    base = tmp_path / "project"
    for rel in (*rp.REQUIRED, *ws.OWN_BINARIES):
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_bytes(unsigned.read_bytes() if rel in ws.OWN_BINARIES else b"ok")
    for rel in ("setup_form.cs", "app.manifest", "frontend/public/favicon.ico"):
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_bytes((ROOT / rel).read_bytes())
    return base


def build(monkeypatch, project, out, *flags):
    for name, value in (("WORK_DIR", project), ("SOURCE_DIR", project), ("OUT_EXE", out)):
        monkeypatch.setattr(build_setup_exe, name, value)
    monkeypatch.setattr(sys, "argv", ["build_setup_exe.py", "--rebuild-zip", *flags])
    build_setup_exe.main()


@windows
def test_a_development_build_needs_no_certificate_and_says_that_it_is_unsigned(project, tmp_path, monkeypatch, capsys):
    out = tmp_path / "Urban Flow Setup.exe"
    build(monkeypatch, project, out)  # with the real compiler
    assert out.is_file() and "DEVELOPMENT BUILD, NOT SIGNED" in capsys.readouterr().out
    assert json.loads(ws.report_path(out).read_text()) == {"build": "development", "signed": False, "files": []}
    with pytest.raises(SigningError, match="not signed"):
        ws.verify([out], "Me")


@windows
def test_a_production_build_signs_copies_and_checks_the_result(project, tmp_path, monkeypatch, signed):
    """signtool is replaced: 'signing' puts a really signed program in place of the file. All checks are the real ones."""
    if ws.find_signtool() is None:
        pytest.skip("needs signtool.exe of the Windows SDK")
    path, publisher = signed
    monkeypatch.setenv("URBAN_FLOW_SIGN_PUBLISHER", publisher)
    monkeypatch.setenv("URBAN_FLOW_SIGN_THUMBPRINT", "A" * 40)
    real, skipped = ws.subprocess.run, []

    def run(command, **options):
        if command[1] != "sign":
            return real(command, **options)
        for target in command[command.index("Urban Flow") + 1:]:
            if Path(target).name in skipped:
                continue
            Path(target).write_bytes(path.read_bytes())
        return subprocess.CompletedProcess(command, 0, "Successfully signed", "")
    monkeypatch.setattr(ws, "subprocess", type("S", (), {"run": staticmethod(run)}))
    before = {name: (project / name).read_bytes() for name in ws.OWN_BINARIES}
    out = tmp_path / "Urban Flow Setup.exe"
    build(monkeypatch, project, out, "--production")
    report = json.loads(ws.report_path(out).read_text())
    assert report["signed"] and [f["file"] for f in report["files"]] == [
        "Urban Flow Setup.exe", "urban_flow_payload.zip/Urban Flow.exe", "urban_flow_payload.zip/updater.exe"]
    assert before == {name: (project / name).read_bytes() for name in ws.OWN_BINARIES}, "the project folder was changed"

    # The standalone ZIP keeps the signed programs, not the unsigned ones of the project folder
    standalone = tmp_path / "standalone.zip"
    make_standalone_zip.build(project / "urban_flow_payload.zip", standalone, project, production=True)
    ws.verify([standalone], publisher, "Urban-Flow/")
    make_standalone_zip.build(project / "urban_flow_payload.zip", standalone, project)
    with pytest.raises(SigningError, match="Urban Flow.exe: not signed"):
        ws.verify([standalone], publisher, "Urban-Flow/")

    # signtool reports success but the installer is not signed: nothing is released
    skipped.append("Urban Flow Setup.exe")
    second = tmp_path / "second.exe"
    with pytest.raises(SigningError, match="not signed"):
        build(monkeypatch, project, second, "--production")
    assert not second.exists() and not ws.report_path(second).exists()


def test_signing_credentials_cannot_get_into_a_package(project, tmp_path, monkeypatch):
    monkeypatch.setenv("URBAN_FLOW_SIGN_PFX_PASSWORD", SECRET)
    (project / "backend" / "settings.py").write_text(f"x = '''{SECRET}'''")
    with pytest.raises(rp.ReleaseBlocked) as caught:
        build_setup_exe.build_payload(tmp_path / "p.zip", project, project)
    assert "backend/settings.py" in str(caught.value) and SECRET not in str(caught.value)
    assert not (tmp_path / "p.zip").exists()
    for name in ("sign.pfx", "sign.p12", "sign.pvk", "sign.snk"):
        assert rp.credential_name(name)
    assert not rp.approved("windows_signing.py")


# ---- Windows protections stay on --------------------------------------------------------------------------------------
def test_nothing_removes_the_mark_of_the_web_or_weakens_windows():
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    bad = re.compile(r"(?i)Unblock-?File|UnblockDirectory|:Zone\.Identifier|ExecutionPolicy\s+(-Scope \w+ )?(Bypass|Unrestricted)"
                     r"|Set-ExecutionPolicy|New-SelfSignedCertificate|Set-MpPreference|Add-MpPreference|VerifiedAndReputablePolicyState"
                     r"|run anyway|(disable|turn off) (windows|smart app|defender|antivirus)")
    found = []
    for rel in rp._tracked(ROOT):
        if rel.endswith((".cs", ".py", ".bat", ".ps1", ".vbs", ".cjs", ".md", ".txt", ".yml")) and not rel.startswith("backend/tests/"):
            if (ROOT / rel).is_file():
                text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
                found += [f"{rel}: {m[0]}" for m in bad.finditer(text)]
    assert found == []


@windows
def test_installer_and_updater_leave_the_mark_of_existing_files(project, tmp_path, monkeypatch):
    if not CSC.is_file():
        pytest.skip("needs the C# compiler of Windows")
    target = tmp_path / "installed" / "frontend"
    target.mkdir(parents=True)
    file = target / "downloaded.exe"
    file.write_bytes(b"MZ")
    mark = Path(f"{file}:Zone.Identifier")
    mark.write_text("[ZoneTransfer]\nZoneId=3\n")
    driver = tmp_path / "Driver.cs"
    driver.write_text("""class Driver { static int Main(string[] a) {
        return UrbanFlowInstaller.SetupForm.PerformInstallationCore(a[0], false, false, null, true) ? 0 : 1; } }""".replace(
        "UrbanFlowInstaller", re.search(r"namespace (\w+)", (ROOT / "setup_form.cs").read_text(encoding="utf-8"))[1]))
    # The real installer first closes every running Urban Flow program of this computer. This copy must not do that.
    source = (ROOT / "setup_form.cs").read_text(encoding="utf-8")
    assert source.count("CloseExistingProcesses(targetDir);") == 1
    installer = tmp_path / "setup_form.cs"
    build_setup_exe.build_payload(tmp_path / "payload.zip", project, project)
    source = build_setup_exe.installer_source(ROOT / "setup_form.cs", tmp_path / "payload.zip")
    installer.write_text(source.replace("CloseExistingProcesses(targetDir);", ""), encoding="utf-8")
    (tmp_path / "installed" / "install.log").write_text("an earlier installation")
    exe = tmp_path / "driver.exe"
    subprocess.run([str(CSC), "/nologo", "/main:Driver", f"/out:{exe}", "/reference:System.IO.Compression.dll",
                    "/reference:System.IO.Compression.FileSystem.dll", f"/resource:{tmp_path / 'payload.zip'},urban_flow_payload.zip",
                    str(installer), str(driver)], check=True)
    assert subprocess.run([str(exe), str(tmp_path / "installed")]).returncode == 0
    assert (tmp_path / "installed" / "launch_app.py").is_file()
    assert "ZoneId=3" in mark.read_text()
    for source in ("launcher.cs", "updater.cs"):
        subprocess.run([str(CSC), "/nologo", "/target:winexe", f"/out:{tmp_path / 'x.exe'}", "/reference:System.IO.Compression.dll",
                        "/reference:System.IO.Compression.FileSystem.dll", str(ROOT / source)], check=True)


def test_the_release_workflow_cannot_upload_an_unsigned_release():
    path = ROOT / ".github/workflows/build-windows.yml"
    if not path.is_file():
        pytest.skip("this copy has no workflows")
    text = path.read_text(encoding="utf-8")
    preflight, build, verify, upload = (text.index(t) for t in (
        "windows_signing.py preflight", "--rebuild-zip --strict", "windows_signing.py verify", "upload-artifact"))
    assert preflight < build < verify < upload
    assert "continue-on-error" not in text and "UNSIGNED-Development" in text
    for line in text.splitlines():
        if "secrets." in line:
            assert re.fullmatch(r"\s+URBAN_FLOW_SIGN_PFX_\w+: \$\{\{ env\.PRODUCTION == 'true' && secrets\.\w+ \|\| '' \}\}", line)
