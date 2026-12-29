# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-10: another web page cannot change anything with the session of a signed-in browser."""
import re
import time
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import main
import security_config
import session_auth

OWN = {"Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"}
CSRF = "X-UF-Session"
CONTROL = "/api/v1/corridor/control-mode"  # changes the runtime below, so an effect can be seen
UNSAFE = [(m, r.path) for r in main.app.routes if isinstance(r, APIRoute) for m in sorted(r.methods - {"GET", "HEAD", "OPTIONS"})]


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "SESSIONS", session_auth.SessionStore(tmp_path / "sessions.sqlite3"))
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)

    class Runtime:
        control_mode = "fixed"

        def set_control_mode(self, value):
            self.control_mode = value
            return value

    # Stand-ins, so that this also runs without the simulator add-on
    monkeypatch.setattr(main, "GLOBAL_CORRIDOR_RUNTIME", Runtime())
    monkeypatch.setattr(main, "_decide_corridor", lambda: None)
    monkeypatch.setattr(main, "SIM_BRIDGE_CLIENT", SimpleNamespace(call=lambda *args: (200, {"ok": True})))
    monkeypatch.setitem(main.SIM_OPERATIONS, "signal_mode", SimpleNamespace(scope="inference:write"))


@pytest.fixture
def session():
    session_id, proof = main.SESSIONS.create()
    return {"Cookie": f"{main.SESSION_COOKIE}={session_id}"}, {CSRF: proof}


def send(headers, method="POST", path=CONTROL, **kwargs):
    client = TestClient(main.app, base_url="http://127.0.0.1:8000")
    kwargs.setdefault("json", {"mode": "independent_adaptive"})
    return client.request(method, path, headers=headers, **kwargs)


def mode():
    return main.GLOBAL_CORRIDOR_RUNTIME.control_mode


def refused(headers, code):
    assert send(headers).status_code == code
    assert mode() == "fixed", "the refused request changed something"


def test_own_page_with_the_secret_works(session):
    cookie, secret = session
    assert send({**cookie, **secret, **OWN}).status_code == 200 and mode() == "independent_adaptive"


@pytest.mark.parametrize("origin", ["http://127.0.0.1:8000", "http://localhost:8000"])
def test_older_browsers_that_send_only_the_origin_work(session, origin):
    cookie, secret = session
    assert send({**cookie, **secret, "Origin": origin}).status_code == 200


def test_development_page_behind_its_proxy_works(session):
    cookie, secret = session
    assert send({**cookie, **secret, "Origin": "http://127.0.0.1:5174", "Sec-Fetch-Site": "same-origin"}).status_code == 200


def test_missing_wrong_and_foreign_secret(session):
    cookie, secret = session
    _, other = main.SESSIONS.create()
    refused({**cookie, **OWN}, 401)
    for bad in ("", "a" * 43, secret[CSRF][:-1], secret[CSRF] + "a", other):  # the last one belongs to another sign-in
        refused({**cookie, **OWN, CSRF: bad}, 401)


def test_the_reported_request(session):
    """Only a cookie, no Origin. The old cookie with the master token is not accepted at all."""
    refused(session[0], 403)
    refused({"Cookie": f"urban_flow_token={security_config.get_or_create_api_token()}"}, 401)


FOREIGN = [
    {}, {"Sec-Fetch-Site": "none"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
    {"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": ""}, {"Origin": "http://127.0.0.1:9999"}, {"Origin": "http://127.0.0.1:8000.evil.example"},
    {"Origin": "https://evil.example", "Sec-Fetch-Site": "same-origin"},
    # another program on a port that is on the list for development
    {"Origin": "http://localhost:3000", "Sec-Fetch-Site": "same-site"}, {"Origin": "http://127.0.0.1:5174", "Sec-Fetch-Site": "cross-site"},
]


@pytest.mark.parametrize("source", FOREIGN)
def test_other_and_unknown_pages_are_refused_even_with_the_secret(session, source):
    cookie, secret = session
    refused({**cookie, **secret, **source}, 403)


def test_two_origins_are_refused(session):
    cookie, secret = session
    pairs = [*cookie.items(), *secret.items(), ("Origin", "http://127.0.0.1:8000"), ("Origin", "https://evil.example")]
    refused(pairs, 403)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "TRACE", "MADEUP"])
def test_every_method_is_checked(session, method):
    cookie, secret = session
    assert send({**cookie, **secret, "Origin": "https://evil.example"}, method, "/api/not/there").status_code == 403


@pytest.mark.parametrize("method, path", UNSAFE)
def test_every_changing_endpoint(session, method, path):
    cookie, secret = session
    path = re.sub(r"\{.*?\}", "a" * 32, path)
    assert send({**cookie, **secret, "Origin": "https://evil.example"}, method, path).status_code == 403
    assert send(cookie, method, path).status_code == 403
    if path != "/api/session/login":  # it starts a session and needs a one-time code instead
        assert send({**cookie, **OWN}, method, path).status_code == 401
        assert send({**cookie, CSRF: "a" * 43, **OWN}, method, path).status_code == 401
    assert main.SESSIONS.get(cookie["Cookie"].split("=", 1)[1], secret[CSRF]), "signed out by a refused request"


def test_the_list_above_is_complete():
    assert len(UNSAFE) >= 20 and ("PUT", "/api/reports/{report_id}/counts") in UNSAFE and ("POST", "/api/analyse-video") in UNSAFE


def test_expired_revoked_and_invalid_cookies(session, monkeypatch):
    cookie, secret = session
    refused({"Cookie": f"{main.SESSION_COOKIE}={'x' * 43}", **secret, **OWN}, 401)
    now = time.time()
    monkeypatch.setattr(session_auth, "_now", lambda: now + session_auth.SESSION_IDLE_SECONDS + 1)
    refused({**cookie, **secret, **OWN}, 401)
    monkeypatch.setattr(session_auth, "_now", lambda: now)
    assert send({**cookie, **secret, **OWN}, path="/api/session/logout").status_code == 200
    refused({**cookie, **secret, **OWN}, 401)


def test_forged_requests_do_not_keep_a_session_alive(session, monkeypatch):
    cookie, secret = session
    now = time.time()
    monkeypatch.setattr(session_auth, "_now", lambda: now + session_auth.SESSION_IDLE_SECONDS - 5)
    refused({**cookie, **OWN}, 401)
    monkeypatch.setattr(session_auth, "_now", lambda: now + session_auth.SESSION_IDLE_SECONDS + 5)
    refused({**cookie, **secret, **OWN}, 401)


def test_other_origins_cannot_ask_to_send_the_secret():
    client = TestClient(main.app, base_url="http://127.0.0.1:8000")
    for origin, code in (("https://evil.example", 400), ("http://localhost:3000", 400)):
        answer = client.options(CONTROL, headers={"Origin": origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": CSRF})
        assert answer.status_code == code


def test_cookie_settings(monkeypatch):
    code = session_auth.create_launch_code()
    client = TestClient(main.app, base_url="http://127.0.0.1:8000")
    answer = client.post("/api/session/login", json={"code": code}, headers=OWN)
    parts = [p.strip().lower() for p in answer.headers["set-cookie"].split(";")]
    assert {"httponly", "secure", "samesite=strict", "path=/"} <= set(parts)
    assert not [p for p in parts if p.startswith("domain")]
    assert 0 < int(next(p for p in parts if p.startswith("max-age")).split("=")[1]) <= session_auth.SESSION_MAX_SECONDS
    assert answer.json()["proof"] not in answer.headers["set-cookie"] and len(answer.json()["proof"]) >= 43


def test_tools_with_a_token_still_work_and_foreign_pages_do_not():
    token = {"X-API-Token": security_config.get_or_create_api_token()}
    refused({**token, "Origin": "https://evil.example"}, 403)
    assert send(token).status_code == 200
