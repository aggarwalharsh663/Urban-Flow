# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-18: what the GitHub workflows may do, what they install, and that they really run the tests."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / ".github" / "workflows"
if not FOLDER.is_dir():
    pytest.skip("this copy has no workflows", allow_module_level=True)

TEXTS = {p.name: p.read_text(encoding="utf-8") for p in FOLDER.iterdir() if p.suffix in (".yml", ".yaml")}
FLOWS = {name: yaml.safe_load(text) for name, text in TEXTS.items()}
CI, RELEASE = FLOWS["ci.yml"], FLOWS["build-windows.yml"]
BUILD = RELEASE["jobs"]["build-windows"]
STEPS = [(name, job, step) for name, flow in FLOWS.items() for job, body in flow["jobs"].items() for step in body.get("steps", [])]
RUNS = [step["run"] for _, _, step in STEPS if "run" in step]


def triggers(flow):
    return flow.get("on", flow.get(True))  # YAML 1.1 reads the word "on" as True


def step_named(job, text):
    return next(s for s in job["steps"] if text in s["name"])


# --- Rights, triggers and secrets ---
@pytest.mark.parametrize("name", FLOWS)
def test_runs_can_only_read_the_code(name):
    assert FLOWS[name]["permissions"] == {"contents": "read"}
    assert not [job for job, body in FLOWS[name]["jobs"].items() if body.get("permissions", {"contents": "read"}) != {"contents": "read"}]


def test_triggers():
    assert set(triggers(CI)) == {"push", "pull_request", "workflow_dispatch", "workflow_call"}
    assert triggers(CI)["push"] == triggers(CI)["pull_request"] == {"branches": ["main"]}
    assert set(triggers(RELEASE)) == {"push", "workflow_dispatch"} and triggers(RELEASE)["push"] == {"tags": ["v*"]}


def test_code_of_a_pull_request_never_meets_a_secret():
    assert "secrets" not in TEXTS["ci.yml"] and "secrets: inherit" not in TEXTS["build-windows.yml"]
    assert not any("self-hosted" in text for text in TEXTS.values())


def test_no_value_is_written_into_a_shell_command():
    assert not [run for run in RUNS if "${{" in run]


def test_secrets_are_not_printed():
    for run in RUNS:
        assert not re.search(r"SIGN_PFX|Get-ChildItem env:|\bprintenv\b|Set-PSDebug|\bset -x\b|GITHUB_ENV", run, re.I)


def test_the_git_token_is_not_left_on_the_disk():
    checkouts = [s for _, _, s in STEPS if s.get("uses", "").startswith("actions/checkout@")]
    assert len(checkouts) == 5 and all(s["with"]["persist-credentials"] is False for s in checkouts)


# --- What gets installed ---
def test_actions_are_pinned_to_a_commit():
    used = re.findall(r"uses: (.+)", "\n".join(TEXTS.values()))
    outside = [u for u in used if not u.startswith("./")]
    assert len(outside) > 5
    for use in outside:
        assert re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", use), use


def test_only_locked_packages_are_installed():
    lines = [line.strip() for run in RUNS for line in run.splitlines()]
    pip = [line for line in lines if "pip install" in line]
    npm = [line for line in lines if re.match(r"npm (ci|install|i)\b", line)]
    assert len(pip) == 3 and all("--require-hashes --only-binary=:all: -r .github/locks/" in line for line in pip)
    assert npm == ["npm ci"] * 2


@pytest.mark.parametrize("name", ["backend.txt", "pytest.txt"])
def test_python_locks_are_complete_and_match_the_app(name):
    lines = [l for l in (ROOT / ".github/locks" / name).read_text().splitlines() if not l.startswith("#")]
    assert lines and all(re.fullmatch(r"[\w.-]+==[\w.!+-]+ --hash=sha256:[0-9a-f]{64}", l) for l in lines)

    def versions(text):
        return {m[1].lower().replace("_", "-"): m[2] for m in re.finditer(r"^([\w.-]+)(?:\[\w+\])?==([^\s;]+)", text, re.M)}

    locked = versions("\n".join(lines))
    app = versions((ROOT / "backend/requirements.lock").read_text())
    assert {n: v for n, v in locked.items() if n in app} == {n: app[n] for n in locked if n in app}
    if name == "backend.txt":
        wanted = versions((ROOT / "backend/requirements.txt").read_text() + "\n" + (ROOT / "backend/requirements-dev.txt").read_text())
        assert wanted.items() <= locked.items(), "run .github/locks/update_locks.py"


def test_every_npm_package_has_a_checksum():
    """Before, 423 of 837 had none, so npm could not notice an exchanged package."""
    packages = json.loads((ROOT / "frontend/package-lock.json").read_text(encoding="utf-8"))["packages"]
    outside = {name: p for name, p in packages.items() if name and not p.get("link")}
    assert len(outside) > 800
    for name, package in outside.items():
        assert package.get("integrity", "").startswith("sha512-") and package["resolved"].startswith("https://registry.npmjs.org/"), name


# --- The tests really run ---
def test_nothing_unrelated_can_stop_the_backend_tests():
    """Before, a file without a copyright header ended the job, and no backend test ran."""
    job = CI["jobs"]["backend-tests"]
    names = [s["name"] for s in job["steps"]]
    assert "needs" not in job and not any("Copyright" in n for n in names)
    assert "backend/tests" in step_named(job, "Pytest")["run"] and "simulator/tests" in step_named(job, "Simulator")["run"]
    assert "copyright-headers" in CI["jobs"]
    assert not any("continue-on-error" in text for text in TEXTS.values())


@pytest.mark.skipif(not shutil.which("powershell"), reason="needs PowerShell")
@pytest.mark.parametrize("broken", [None, "a.test.mjs"])
def test_every_electron_test_file_runs_and_a_failure_counts(tmp_path, broken):
    (tmp_path / "test").mkdir()
    for name in ("a.test.mjs", "b.test.mjs", "c.electron.cjs"):
        (tmp_path / "test" / name).touch()
    (tmp_path / "node.cmd").write_text(f'@echo off\necho ran %1\nif "%1"=="test/{broken}" exit /b 1\n')
    result = powershell(step_named(CI["jobs"]["frontend-tests"], "Electron")["run"].replace("node ", ".\\node.cmd "), tmp_path)
    assert re.findall(r"ran \"?test/(\w)", result.stdout) == ["a", "b"], result.stderr
    assert (result.returncode != 0) is (broken is not None)


def powershell(script, folder, **env):
    import os

    file = folder / "step.ps1"  # as GitHub does it
    file.write_text("# Urban Flow\n$ErrorActionPreference = 'stop'\n" + script + "\nif ((Test-Path -LiteralPath variable:\\LASTEXITCODE)) { exit $LASTEXITCODE }\n", encoding="utf-8-sig")
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "RemoteSigned", "-File", str(file)], cwd=folder,
                          env={**os.environ, **env}, capture_output=True, text=True, timeout=60)


@pytest.mark.skipif(not shutil.which("powershell"), reason="needs PowerShell")
@pytest.mark.parametrize("missing", [False, True])
def test_copyright_check_looks_at_our_files_only(tmp_path, missing):
    import os

    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor/three.min.js").write_text("// MIT, other authors")
    (tmp_path / "ours.py").write_text("print()" if missing else "# Urban Flow")
    path = str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]
    result = powershell(CI["jobs"]["copyright-headers"]["steps"][-1]["run"], tmp_path, PATH=path)
    assert (result.returncode != 0) is missing, result.stdout + result.stderr
    assert "three" not in result.stdout and ("ours.py" in result.stdout) is missing


# --- Production releases ---
def evaluate(expression, event, production, checks):
    text = expression.replace("${{", "").replace("}}", "").strip()
    text = text.replace("needs.checks.result", repr(checks)).replace("github.event_name", repr(event))
    text = text.replace("inputs.production", repr(production)).replace("!cancelled()", "True")
    text = re.sub(r"\btrue\b", "True", text).replace("&&", " and ").replace("||", " or ")
    return eval(text)  # an expression from our own file


@pytest.mark.parametrize("event, production, checks, builds, environment", [
    ("push", None, "success", True, "release"),
    ("push", None, "failure", False, "release"),
    ("push", None, "skipped", False, "release"),
    ("workflow_dispatch", True, "success", True, "release"),
    ("workflow_dispatch", True, "failure", False, "release"),
    ("workflow_dispatch", False, "skipped", True, "development"),
])
def test_a_production_release_needs_passed_checks(event, production, checks, builds, environment):
    assert RELEASE["jobs"]["checks"]["uses"] == "./.github/workflows/ci.yml" and BUILD["needs"] == "checks"
    assert bool(evaluate(RELEASE["jobs"]["checks"]["if"], event, production, checks)) is (environment == "release")
    assert bool(evaluate(BUILD["if"], event, production, checks)) is builds
    assert evaluate(BUILD["environment"], event, production, checks) == environment


@pytest.mark.skipif(not (shutil.which("powershell") and shutil.which("git")), reason="needs PowerShell and git")
def test_a_production_release_comes_from_the_main_branch(tmp_path):
    assert BUILD["steps"][0]["with"]["fetch-depth"] == 0 and BUILD["steps"][1]["if"] == "env.PRODUCTION == 'true'"

    def git(*args, folder=tmp_path / "work"):
        settings = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run(["git", *settings, *args], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q", "-b", "main", str(tmp_path / "work"), folder=tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "released")
    released = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", "newer")
    git("checkout", "-q", "-b", "other")
    git("commit", "-q", "--allow-empty", "-m", "not reviewed")
    other = git("rev-parse", "HEAD")
    git("clone", "-q", str(tmp_path / "work"), str(tmp_path / "clone"), folder=tmp_path)
    script = BUILD["steps"][1]["run"]
    assert powershell(script, tmp_path / "clone", GITHUB_SHA=released).returncode == 0
    result = powershell(script, tmp_path / "clone", GITHUB_SHA=other)
    assert result.returncode != 0 and "main branch" in result.stderr


def test_release_build_uses_no_shared_cache():
    assert not [s for s in BUILD["steps"] if "cache" in s.get("with", {})]
