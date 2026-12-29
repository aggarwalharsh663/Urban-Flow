# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
CM-1: two simulations in one app. What can a page of either simulation do with the user's session cookie?
CM-2: the requests of the audit to the emergency simulation. test_fm1_fm2_fm3.py has the other values.
CM-3: no files in Git that nobody needs, and no paths of one person's computer.
"""
import hashlib
import re
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import security_config
import session_auth

ROOT = Path(__file__).resolve().parents[2]
APP, CORRIDOR = "http://127.0.0.1:8000", "http://127.0.0.1:8765"
OTHERS = [CORRIDOR, "http://localhost:8765", "null"]  # both simulators; the campus page has no origin


# ---- CM-1 -------------------------------------------------------------------------------------------------------------
@pytest.fixture
def signed_in(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)
    monkeypatch.setattr(main, "SESSIONS", session_auth.SessionStore(tmp_path / "s.sqlite3"))
    session_id, proof = main.SESSIONS.create()
    page = TestClient(main.app, base_url=APP, headers={"Cookie": f"{main.SESSION_COOKIE}={session_id}"}, raise_server_exceptions=False)
    page.proof = proof
    return page


def api(method):
    return sorted({r.path for r in main.app.routes if r.path.startswith("/api/") and method in (getattr(r, "methods", None) or ())})


def from_page(origin):
    """What a browser sends. Both ports of 127.0.0.1 are the same site, so the session cookie comes along."""
    return {"Origin": origin, "Sec-Fetch-Site": "same-site" if "127.0.0.1" in origin else "cross-site"}


@pytest.mark.parametrize("origin", OTHERS)
def test_no_simulator_page_can_change_anything_with_the_cookie(signed_in, origin):
    changing = [(m, p) for m in ("POST", "PUT", "DELETE", "PATCH") for p in api(m)]
    assert len(changing) > 10
    for method, path in changing:
        for more in ({}, {"X-UF-Session": signed_in.proof}):  # a browser would not send the second one, see below
            answer = signed_in.request(method, path, json={}, headers={**from_page(origin), **more})
            assert answer.status_code == 403, (method, path, more)


@pytest.mark.parametrize("origin", OTHERS)
def test_no_simulator_page_can_read_or_send_the_session_secret(signed_in, origin):
    for path in api("GET"):
        answer = signed_in.get(path, headers=from_page(origin))
        assert "access-control-allow-origin" not in answer.headers, path
    asked = {"Origin": origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-uf-session"}
    answer = signed_in.options("/api/simulate", headers=asked)
    assert "access-control-allow-origin" not in answer.headers and "x-uf-session" not in answer.headers.get("access-control-allow-headers", "").lower()
    assert origin not in security_config.get_allowed_origins()


def test_the_app_itself_still_works(signed_in):
    own = {"Origin": APP, "Sec-Fetch-Site": "same-origin", "X-UF-Session": signed_in.proof}
    assert signed_in.post("/api/v1/traffic-input/source", json={"source": 1}, headers=own).status_code == 400  # past the sign-in, wrong value
    assert signed_in.post("/api/v1/traffic-input/source", json={"source": 1}, headers={**own, "X-UF-Session": "x"}).status_code == 401


def test_only_the_two_known_frames_and_both_in_a_sandbox():
    rules = main.app and TestClient(main.app, base_url=APP).get("/").headers["content-security-policy"]
    assert re.search(r"frame-src ([^;]*);", rules).group(1).split() == ["'self'", CORRIDOR]
    frames = {}
    for path in (ROOT / "frontend/src").rglob("*.[jt]sx"):
        if "test" not in path.parts:
            for tag in re.findall(r"<iframe\b(.*?)/?>", path.read_text(encoding="utf-8"), re.S):
                frames[path.name] = tag
    assert frames and set(frames) <= {"VitLive.jsx", "UnifiedCorridorDashboard.jsx"}, "a new frame: add it to SECURITY.md and check its rights"
    assert all("sandbox=" in tag for tag in frames.values())
    campus = TestClient(main.app, base_url=APP).get("/vit-sim/index.html").headers["content-security-policy"]
    assert "sandbox allow-scripts" in campus and "allow-same-origin" not in campus  # also in a window of its own


# ---- CM-2 -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("body", ['{"eta_seconds":"x"}', '{"eta_seconds":null}'])
def test_the_requests_of_the_audit_are_refused(monkeypatch, body):
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)
    headers = {"X-API-Token": security_config.get_or_create_api_token(), "Content-Type": "application/json"}
    answer = TestClient(main.app, raise_server_exceptions=False).post("/api/v1/corridor/emergency/simulate", content=body, headers=headers)
    assert answer.status_code == 400 and "eta_seconds" in answer.text and "Traceback" not in answer.text


# ---- CM-3 -------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def tracked():
    if not (ROOT / ".git").exists() or not shutil.which("git"):
        pytest.skip("not a Git checkout")
    names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    return [n for n in names if n and (ROOT / n).is_file()]


def test_no_file_is_in_git_twice(tracked):
    same = defaultdict(list)
    for name in tracked:
        data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        if len(data) > 2000 and not name.startswith("frontend/dist/"):  # the built page has copies of frontend/public
            same[hashlib.sha256(data).hexdigest()].append(name)
    needed = ["backend/sim_bridge_contracts.py", "simulator/simulation/bridge_contracts.py"]  # the simulator also runs without the backend
    assert [names for names in same.values() if len(names) > 1 and sorted(names) != needed] == []


def test_no_build_folders_or_local_settings_in_git(tracked):
    assert [n for n in tracked if re.search(r"(^|/)(\.wrangler|\.output|\.nitro|\.vinxi|runs|node_modules|__pycache__)/", n)] == []


def test_no_paths_of_one_computer(tracked):
    code = [n for n in tracked if n.endswith((".py", ".bat", ".ps1", ".json", ".yml", ".toml", ".cjs", ".mjs")) and "/tests/" not in n and "/test/" not in n]
    assert code
    found = [n for n in code if re.search(r"[A-Za-z]:\\{1,2}Users\\{1,2}(?!My Name)\w", (ROOT / n).read_text(encoding="utf-8", errors="ignore"))]
    assert found == []  # "My Name" is the example in a comment of main.cjs


def test_every_training_folder_and_model_is_explained(tracked):
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    folders = {n.split("/")[0] + "/" for n in tracked if "SimTraining" in n.split("/")[0] or n.startswith("blender/")}
    models = {n for n in tracked if n.endswith((".pt", ".onnx", ".torchscript"))}
    assert folders and models
    assert [n for n in sorted(folders | models) if f"`{n}`" not in text] == []
