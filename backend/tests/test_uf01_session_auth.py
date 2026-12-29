# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-01: GET / used to hand the master API token to every visitor in a cookie."""

import base64
import re
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import main
import security_config
import session_auth
from session_auth import SESSION_COOKIE, SessionStore, create_launch_code

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://127.0.0.1:8000"
MASTER = security_config.get_or_create_api_token()
CONTROL = {
    "junctions": [
        {
            "id": "J2", "name": "H Block", "current": 0, "elapsed": 200,
            "approaches": [
                {"from_deg": 0, "vehicles": 0, "stopped": 0, "wait_seconds": 0},
                {"from_deg": 180, "vehicles": 5, "stopped": 5, "wait_seconds": 9},
            ],
        }
    ]
}
PLAN = {"junction_name": "UF01", "counts": {"North": 5, "South": 6, "East": 7, "West": 8}}


@pytest.fixture(autouse=True)
def own_session_store(tmp_path, monkeypatch):
    monkeypatch.setattr(session_auth.SESSIONS, "db_path", tmp_path / "sessions.sqlite3")
    monkeypatch.setattr(session_auth.SESSIONS, "_ready", False)


@pytest.fixture
def clock(monkeypatch):
    """Lets a test move time forward."""
    class Clock:
        now = session_auth._now()

        def forward(self, seconds):
            self.now += seconds

    c = Clock()
    monkeypatch.setattr(session_auth, "_now", lambda: c.now)
    return c


def browser() -> TestClient:
    """https keeps the Secure cookie in the test client; real browsers also do so for http://127.0.0.1."""
    return TestClient(main.app, base_url="https://127.0.0.1", headers={"Host": "127.0.0.1:8000", "Origin": ORIGIN})


def signed_in() -> TestClient:
    client = browser()
    sign_in(client)
    return client


def sign_in(client: TestClient) -> None:
    response = client.post("/api/session/login", json={"code": create_launch_code()})
    assert response.status_code == 200
    client.headers["X-UF-Session"] = response.json()["proof"]


def stolen(client: TestClient) -> dict:
    """Everything the browser sends for a session: cookie and proof."""
    return {"Cookie": f"{SESSION_COOKIE}={client.cookies[SESSION_COOKIE]}", "X-UF-Session": client.headers["X-UF-Session"]}


def control(client, **kwargs) -> int:
    return client.post("/api/vit/control", json=CONTROL, **kwargs).status_code


# --- The original vulnerability ---------------------------------------------

@pytest.mark.parametrize("path", ["/", "/index.html", "/?x=1", "/vit-sim/", "/api/health", "/api/session", "/api/copyright"])
def test_public_pages_give_nothing_away(path):
    client = browser()
    response = client.get(path)
    assert response.status_code == 200
    assert "set-cookie" not in response.headers
    assert MASTER not in response.text and MASTER not in str(response.headers)
    assert control(client) == 401


def test_opening_the_page_with_a_guessed_cookie_starts_no_session():
    client = browser()
    client.get("/", headers={"Cookie": f"{SESSION_COOKIE}={'a' * 43}"})
    assert control(client) == 401
    assert client.get("/api/session").json() == {"authenticated": False}


def test_master_token_in_the_old_cookie_is_refused_and_deleted(tmp_path, monkeypatch):
    _fresh_token_state(tmp_path, monkeypatch)
    client = browser()
    master = security_config.get_or_create_api_token()
    cookie = {"Cookie": f"urban_flow_token={master}"}
    assert control(client, headers=cookie) == 401
    response = client.get("/", headers=cookie)
    deleted = response.headers["set-cookie"]
    assert deleted.startswith("urban_flow_token=") and "Max-Age=0" in deleted and master not in deleted


def test_master_token_is_no_session_id_and_no_sign_in_code():
    client = browser()
    assert control(client, headers={"Cookie": f"{SESSION_COOKIE}={MASTER}"}) == 401
    assert client.post("/api/session/login", json={"code": MASTER}).status_code == 401


def test_frontend_files_contain_no_credentials():
    checked = 0
    for folder in (ROOT / "frontend" / "dist" / "client", ROOT / "frontend" / "src", ROOT / "vit_sim"):
        for file in folder.rglob("*"):
            if file.suffix in {".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".json", ".map"}:
                text = file.read_text(encoding="utf-8", errors="ignore")
                assert MASTER not in text, file
                assert "VITE_API_TOKEN" not in text, file
                checked += 1
    assert checked > 50


def test_the_page_in_use_never_sends_a_token_header():
    """Follows the scripts that index.html really loads, not left-overs of earlier builds."""
    client = ROOT / "frontend" / "dist" / "client"
    seen, todo = set(), set(re.findall(r"assets/([\w.-]+\.js)", (client / "index.html").read_text(encoding="utf-8")))
    while todo:
        name = todo.pop()
        file = client / "assets" / name
        if name in seen or not file.is_file():
            continue
        seen.add(name)
        text = file.read_text(encoding="utf-8")
        assert "X-API-Token" not in text and "urban_flow_token" not in text, name
        todo |= set(re.findall(r"[\w-]+\.js", text))
    assert seen
    assert any("/api/session/login" in (client / "assets" / n).read_text(encoding="utf-8") for n in seen)


# --- Signing in --------------------------------------------------------------

def test_sign_in_gives_an_opaque_protected_cookie():
    client = browser()
    response = client.post("/api/session/login", json={"code": create_launch_code()})
    assert response.status_code == 200 and response.json()["scopes"] == ["inference:write", "read", "reports:write"]
    cookie = response.headers["set-cookie"]
    attributes = {part.strip().lower() for part in cookie.split(";")[1:]}
    assert {"httponly", "secure", "samesite=strict", "path=/api"} <= attributes
    assert not any(a.startswith("domain") for a in attributes)
    assert MASTER not in cookie + response.text and client.cookies[SESSION_COOKIE] not in response.text
    assert response.json()["proof"] not in cookie


def test_signed_in_browser_can_use_the_simulation_and_plans():
    client = signed_in()
    decision = client.post("/api/vit/control", json=CONTROL)
    assert decision.status_code == 200 and decision.json()["commands"][0]["approach"] == 1
    plan = client.post("/api/simulate", json=PLAN)
    assert plan.status_code == 200
    report = f"/api/reports/{plan.json()['report_id']}"
    assert client.get(report).status_code == 200
    assert client.put(f"{report}/cycle", json={"green_budget": 150}).status_code == 200
    health = client.get("/api/health").json()
    assert health["auth_method"] == "session" and "model_available" in health


def test_launch_code_works_once():
    code = create_launch_code()
    assert browser().post("/api/session/login", json={"code": code}).status_code == 200
    assert browser().post("/api/session/login", json={"code": code}).status_code == 401


def test_launch_code_used_by_many_at_once_gives_one_session():
    code = create_launch_code()
    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(lambda _: session_auth.SESSIONS.create(launch_code=code), range(24)))
    assert sum(r is not None for r in results) == 1


def test_expired_or_changed_launch_codes_are_refused(clock):
    code = create_launch_code()
    kind, expiry, nonce, signature = code.split(".")
    for bad in (
        f"{kind}.{int(expiry) + 60}.{nonce}.{signature}",
        f"{kind}.{expiry}.{nonce}x.{signature}",
        f"{kind}.{expiry}.{nonce}.{signature[:-2]}",
        "uflc1...", "x", "päss.☃.a.b", f"{kind}.{'9' * 100}.{nonce}.{signature}",
    ):
        assert browser().post("/api/session/login", json={"code": bad}).status_code == 401, bad
    clock.forward(session_auth.LAUNCH_CODE_SECONDS + 1)
    assert browser().post("/api/session/login", json={"code": code}).status_code == 401


def test_sign_in_attempts_are_limited():
    client = browser()
    codes = [client.post("/api/session/login", json={"code": "wrong"}).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[-1] == 429


def test_sign_in_from_another_page_is_refused():
    code = create_launch_code()
    client = TestClient(main.app, base_url="https://127.0.0.1", headers={"Host": "127.0.0.1:8000"})
    assert client.post("/api/session/login", json={"code": code}, headers={"Origin": "http://127.0.0.1:9999"}).status_code == 403
    assert client.post("/api/session/login", json={"code": code}).status_code == 403


def test_new_sign_in_replaces_the_id_and_ends_the_old_session():
    client = signed_in()
    old = stolen(client)
    assert control(browser(), headers=old) == 200
    sign_in(client)
    assert stolen(client)["Cookie"] != old["Cookie"]
    assert control(browser(), headers=old) == 401


# --- Invalid, expired, revoked, replaced ---------------------------------------

@pytest.mark.parametrize("value", ["", "x", "a" * 43, "a" * 5000, "' OR 1=1 --" + "a" * 40])
def test_invalid_sessions_are_refused(value):
    assert control(browser(), headers={"Cookie": f"{SESSION_COOKIE}={value}"}) == 401


def test_idle_session_expires(clock):
    client = signed_in()
    clock.forward(session_auth.SESSION_IDLE_SECONDS - 5)
    assert control(client) == 200
    clock.forward(session_auth.SESSION_IDLE_SECONDS + 1)
    assert control(client) == 401
    assert client.get("/api/session").json() == {"authenticated": False}


def test_busy_session_still_ends_at_its_maximum_age(clock):
    client = signed_in()
    steps = int(session_auth.SESSION_MAX_SECONDS // 600)
    for _ in range(steps - 1):
        clock.forward(600)
        assert client.get("/api/session").json()["authenticated"]
    clock.forward(601)
    assert control(client) == 401


def test_sign_out_revokes_on_the_server():
    client = signed_in()
    copy = stolen(client)
    assert control(browser(), headers=copy) == 200
    response = client.post("/api/session/logout")
    assert response.status_code == 200 and "Max-Age=0" in response.headers["set-cookie"]
    assert control(browser(), headers=copy) == 401
    assert control(client) == 401


def test_revoke_all_signs_out_every_browser():
    one, two = signed_in(), signed_in()
    assert one.post("/api/session/revoke-all").json()["revoked"] == 2
    assert control(one) == control(two) == 401


def test_revoke_all_with_a_token_needs_admin():
    client = signed_in()
    limited = security_config.generate_scoped_token("inference:write")
    tool = TestClient(main.app)
    assert tool.post("/api/session/revoke-all", headers={"X-API-Token": limited}).status_code == 403
    assert control(client) == 200
    assert tool.post("/api/session/revoke-all", headers={"X-API-Token": MASTER}).status_code == 200
    assert control(client) == 401


def test_session_id_is_rotated(clock):
    client = signed_in()
    old = stolen(client)
    clock.forward(session_auth.SESSION_ROTATE_SECONDS + 1)
    assert control(client) == 200
    new = stolen(client)
    assert new["Cookie"] != old["Cookie"]
    assert control(browser(), headers=old) == 200  # requests already on their way
    clock.forward(session_auth.ROTATION_GRACE_SECONDS + 1)
    assert control(browser(), headers=old) == 401
    assert control(client) == 200
    assert client.post("/api/session/logout").status_code == 200
    assert control(browser(), headers=new) == 401


def test_rotation_does_not_extend_the_maximum_age(clock):
    client = signed_in()
    end = client.get("/api/session").json()["expires_at"]
    clock.forward(session_auth.SESSION_ROTATE_SECONDS + 1)
    client.get("/api/session")
    assert client.get("/api/session").json()["expires_at"] == end


def test_parallel_requests_rotate_once(clock):
    created = session_auth.SESSIONS.create()
    clock.forward(session_auth.SESSION_ROTATE_SECONDS + 1)
    session = session_auth.SESSIONS.get(*created)
    with ThreadPoolExecutor(12) as pool:
        ids = [i for i in pool.map(lambda _: session_auth.SESSIONS.rotate(session), range(24)) if i]
    assert len(ids) == 1


def test_revoked_session_cannot_be_rotated_back_to_life():
    session = session_auth.SESSIONS.get(*session_auth.SESSIONS.create())
    session_auth.SESSIONS.revoke(session)
    assert session_auth.SESSIONS.rotate(session) is None


def test_replacing_the_master_token_ends_everything(tmp_path, monkeypatch):
    monkeypatch.delenv("URBAN_FLOW_API_TOKEN", raising=False)
    monkeypatch.setattr(security_config, "TOKEN_FILE", tmp_path / ".token")
    monkeypatch.setattr(security_config, "_api_token_cache", None)
    monkeypatch.setattr(security_config, "_api_token_source", None)
    old = security_config.get_or_create_api_token()
    client, code = signed_in(), create_launch_code()
    security_config.rotate_api_token()
    assert security_config.get_or_create_api_token() != old
    assert control(client) == 401
    assert browser().post("/api/session/login", json={"code": code}).status_code == 401
    assert control(TestClient(main.app), headers={"X-API-Token": old}) == 401


# --- Protection of each endpoint -----------------------------------------------

PUBLIC = {"/api/health", "/api/copyright", "/api/session", "/api/session/login"}


def test_every_other_api_endpoint_refuses_strangers():
    client, checked = browser(), 0
    for route in main.app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith(("/api/", "/uploads/")) or route.path in PUBLIC:
            continue
        for method in route.methods - {"HEAD", "OPTIONS"}:
            security_config.GLOBAL_RATE_LIMITER.reset()
            path = re.sub(r"\{filename\}", "a.jpg", re.sub(r"\{report_id\}", "a" * 32, route.path))
            assert client.request(method, path).status_code == 401, f"{method} {route.path}"
            checked += 1
    assert checked >= 25


def test_changes_from_other_local_pages_are_refused():
    """SameSite=Strict still sends the cookie for pages on other ports of the same computer."""
    session = stolen(signed_in())
    client = TestClient(main.app, base_url="https://127.0.0.1", headers={"Host": "127.0.0.1:8000"})
    assert control(client, headers={**session, "Origin": "http://127.0.0.1:9999"}) == 403
    assert control(client, headers=session) == 403
    assert control(client, headers={**session, "Sec-Fetch-Site": "same-site"}) == 403
    assert control(client, headers={**session, "Sec-Fetch-Site": "same-origin"}) == 200


def test_wrong_token_header_does_not_fall_back_to_the_session():
    client = signed_in()
    assert control(client, headers={"X-API-Token": "wrong"}) == 401
    assert control(client, headers={"Authorization": "Basic abc"}) == 401


def test_tokens_in_headers_still_work_for_tools():
    tool = TestClient(main.app)
    assert control(tool, headers={"X-API-Token": MASTER}) == 200
    assert control(tool, headers={"Authorization": f"Bearer {MASTER}"}) == 200
    assert control(tool, headers={"X-API-Token": security_config.generate_scoped_token("read")}) == 403


def test_uploads_are_private():
    name = "uf01test.jpg"
    (main.UPLOAD_DIR / name).write_bytes(b"\xff\xd8\xff\xe0test")
    try:
        client = signed_in()
        response = client.get(f"/api/uploads/{name}")
        assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
        assert browser().get(f"/api/uploads/{name}").status_code == 401
    finally:
        (main.UPLOAD_DIR / name).unlink(missing_ok=True)


def test_a_cookie_alone_is_useless():
    """Another server on this computer can receive the cookie, because cookies ignore the port."""
    client, other = signed_in(), signed_in()
    cookie = {"Cookie": stolen(client)["Cookie"]}
    name = "uf01cookie.jpg"
    (main.UPLOAD_DIR / name).write_bytes(b"\xff\xd8\xff\xe0test")
    try:
        assert browser().get(f"/api/uploads/{name}", headers=cookie).status_code == 401
    finally:
        (main.UPLOAD_DIR / name).unlink(missing_ok=True)
    assert control(browser(), headers=cookie) == 401
    assert control(browser(), headers={**cookie, "X-UF-Session": "a" * 43}) == 401
    assert control(browser(), headers={**cookie, "X-UF-Session": other.headers["X-UF-Session"]}) == 401
    assert browser().get("/api/session", headers=cookie).json() == {"authenticated": False}
    assert "model_available" not in browser().get("/api/health", headers=cookie).json()
    assert browser().post("/api/session/logout", headers=cookie).status_code == 401
    assert control(client) == 200


def test_the_proof_alone_is_useless():
    assert control(browser(), headers={"X-UF-Session": signed_in().headers["X-UF-Session"]}) == 401


# --- Storage ------------------------------------------------------------------

def test_only_hashes_are_stored(tmp_path):
    client = signed_in()
    stored = b"".join(p.read_bytes() for p in tmp_path.glob("sessions.sqlite3*"))
    for secret in (client.cookies[SESSION_COOKIE], client.headers["X-UF-Session"], MASTER):
        assert secret.encode() not in stored


def test_broken_storage_denies_access(monkeypatch):
    client = signed_in()

    def broken(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(session_auth.sqlite3, "connect", broken)
    assert control(client) == 401
    assert browser().post("/api/session/login", json={"code": create_launch_code()}).status_code == 503


def test_revocation_reaches_other_worker_processes():
    here = session_auth.SESSIONS
    other = SessionStore(here.db_path)
    session = here.create()
    assert other.get(*session)
    other.revoke(other.get(*session))
    assert here.get(*session) is None


def test_number_of_sessions_is_limited():
    first = session_auth.SESSIONS.create()
    for _ in range(session_auth.MAX_ACTIVE_SESSIONS):
        newest = session_auth.SESSIONS.create()
    assert session_auth.SESSIONS.get(*first) is None and session_auth.SESSIONS.get(*newest)


# --- Tokens that may already have leaked ----------------------------------------

def test_token_from_a_leaking_version_is_replaced_once(tmp_path, monkeypatch):
    leaked = "L" * 43
    file = tmp_path / ".token"
    if sys.platform == "win32":
        file.write_text("DPAPI:" + base64.b64encode(security_config._dpapi_protect(leaked.encode())).decode(), encoding="utf-8")
    else:
        file.write_text(leaked, encoding="utf-8")
    monkeypatch.delenv("URBAN_FLOW_API_TOKEN", raising=False)
    monkeypatch.setattr(security_config, "TOKEN_FILE", file)
    monkeypatch.setattr(security_config, "_api_token_cache", None)
    monkeypatch.setattr(security_config, "_api_token_source", None)
    fresh = security_config.get_or_create_api_token()
    assert fresh != leaked and not security_config.verify_api_token(leaked)
    monkeypatch.setattr(security_config, "_api_token_cache", None)
    assert security_config.get_or_create_api_token() == fresh


def _fresh_token_state(tmp_path, monkeypatch, env=None):
    monkeypatch.setattr(security_config, "TOKEN_FILE", tmp_path / ".token")
    monkeypatch.setattr(security_config, "_api_token_cache", None)
    monkeypatch.setattr(security_config, "_api_token_source", None)
    if env:
        monkeypatch.setenv("URBAN_FLOW_API_TOKEN", env)
    else:
        monkeypatch.delenv("URBAN_FLOW_API_TOKEN", raising=False)


@pytest.mark.parametrize("env", [None, "self-set-master-token-of-the-owner-123456"])
def test_master_token_found_in_a_browser_is_blocked_at_once(tmp_path, monkeypatch, env):
    _fresh_token_state(tmp_path, monkeypatch, env)
    leaked = security_config.get_or_create_api_token()
    assert env is None or leaked == env
    tool = TestClient(main.app)
    assert control(tool, headers={"X-API-Token": leaked}) == 200
    browser().get("/", headers={"Cookie": "urban_flow_token=something-else"})
    assert control(tool, headers={"X-API-Token": leaked}) == 200
    browser().get("/", headers={"Cookie": f"urban_flow_token={leaked}"})
    assert control(tool, headers={"X-API-Token": leaked}) == 401
    monkeypatch.setattr(security_config, "_api_token_cache", None)  # a restart does not bring it back
    assert security_config.get_or_create_api_token() != leaked
    assert signed_in().get("/api/session").json()["authenticated"]


def test_changing_the_key_also_replaces_a_self_set_token_in_running_processes(tmp_path, monkeypatch):
    old = "self-set-master-token-of-the-owner-654321"
    _fresh_token_state(tmp_path, monkeypatch, old)
    assert security_config.get_or_create_api_token() == old
    running = (security_config._api_token_source, security_config._api_token_cache)
    security_config.rotate_api_token()
    new = security_config.get_or_create_api_token()
    # another process still has the old value in memory
    monkeypatch.setattr(security_config, "_api_token_source", running[0])
    monkeypatch.setattr(security_config, "_api_token_cache", running[1])
    assert security_config.get_or_create_api_token() == new != old
    monkeypatch.setenv("URBAN_FLOW_API_TOKEN", "a-new-self-set-token-of-the-owner-999")
    monkeypatch.setattr(security_config, "_api_token_cache", None)
    assert security_config.get_or_create_api_token() == "a-new-self-set-token-of-the-owner-999"


def test_built_page_is_complete_and_not_ignored_by_git():
    client = ROOT / "frontend" / "dist" / "client"
    names = set(re.findall(r"assets/([\w.-]+\.(?:js|css))", (client / "index.html").read_text(encoding="utf-8")))
    assert names and all((client / "assets" / n).is_file() for n in names)
    if not (ROOT / ".git").exists() or not shutil.which("git"):
        pytest.skip("not a Git working copy")
    ignored = subprocess.run(
        ["git", "check-ignore", "--no-index", *(f"frontend/dist/client/assets/{n}" for n in names)],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    assert ignored.returncode == 1, ignored.stdout


# --- Launchers ------------------------------------------------------------------

def test_command_line_makes_a_working_link():
    """A launcher in another process of the same user can sign a browser in."""
    result = subprocess.run(
        [sys.executable, str(ROOT / "backend" / "session_auth.py"), "link", "--section", "vit-live"],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT),
    )
    match = re.fullmatch(r"http://127\.0\.0\.1:8000/#login=(\S+)&section=vit-live", result.stdout.strip())
    assert match, result.stderr
    assert MASTER not in result.stdout + result.stderr
    assert browser().post("/api/session/login", json={"code": match[1]}).status_code == 200


@pytest.mark.parametrize("launcher", ["run_web.py", "run_vit_demo.py", "launch_app.py"])
def test_launchers_open_a_signed_in_page(launcher):
    text = (ROOT / launcher).read_text(encoding="utf-8")
    assert "login_url" in text or "session_auth.py" in text
    assert "get_or_create_api_token" not in text


def test_dev_server_does_not_get_the_master_token_by_default():
    text = (ROOT / "frontend" / "run-frontend.bat").read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if "get_or_create_api_token" in l)
    before = text[: text.index(line)].rstrip().splitlines()[-1]
    assert 'URBAN_FLOW_DEV_PROXY_AUTH%"=="1"' in before
