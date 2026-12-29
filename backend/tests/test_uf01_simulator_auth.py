# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""The corridor simulator (port 8765) used to accept commands from every program on the computer."""

import http.client
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sim_bridge_client import SimBridgeClient
from sim_bridge_contracts import create_sim_login_code

ROOT = Path(__file__).resolve().parents[2]
PORT = 18766
TOKEN = "uf01_test_bridge_token_0123456789abcdefghij"
SIM = ROOT / "simulator" / "main" / "game.py"

if not SIM.is_file():
    pytest.skip("The corridor simulator is not part of this copy", allow_module_level=True)


def call(method, path, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    data = None if body is None else json.dumps(body)
    connection.request(method, path, data, {"Content-Type": "application/json", **(headers or {})})
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    return response.status, raw


@pytest.fixture(scope="module", autouse=True)
def simulator():
    import os

    process = subprocess.Popen(
        [sys.executable, str(SIM), "--no-browser", "--port", str(PORT)],
        cwd=str(ROOT / "simulator"), env={**os.environ, "URBANFLOW_BRIDGE_TOKEN": TOKEN},
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                if call("GET", "/")[0] == 200:
                    break
            except OSError:
                time.sleep(0.15)
        yield
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.fixture(scope="module")
def session():
    status, raw = call("POST", "/api/session/login", {"code": create_sim_login_code(TOKEN)})
    assert status == 200
    return {"X-UF-Sim-Session": json.loads(raw)["session"]}


GETS = ["/api/state", "/api/scenarios", "/api/sumo_status", "/api/clip_download?clip=clip_20260101_000000&file=north.mp4", "/api/unknown"]
POSTS = [
    "/api/scenario", "/api/signal_mode", "/api/signal_manual", "/api/generator", "/api/corridor", "/api/select_junction",
    "/api/spawn_emergency", "/api/sim_control", "/api/export", "/api/sumo_generate", "/api/save_clips", "/api/session/logout",
]


def test_strangers_are_refused_everywhere():
    for path in GETS:
        assert call("GET", path)[0] == 401, path
        assert call("GET", path, headers={"X-UF-Sim-Session": "a" * 43})[0] == 401, path
    for path in POSTS:
        time.sleep(0.05)
        assert call("POST", path, {})[0] in (401, 429), path


def test_page_is_public_but_gives_nothing_away():
    status, raw = call("GET", "/")
    assert status == 200 and TOKEN.encode() not in raw and b"/js/session.js" in raw


def test_signed_in_page_can_control(session):
    time.sleep(5.2)  # the rate limit of the test before
    status, raw = call("GET", "/api/state", headers=session)
    assert status == 200 and b"signals" in raw
    assert call("POST", "/api/sim_control", {"speed_mult": 2}, session)[0] == 200
    assert call("POST", "/api/signal_manual", {"int_id": "INT_B", "action": "ALL_RED"}, session)[0] == 200


def test_sign_in_code_works_once_and_only_if_genuine():
    code = create_sim_login_code(TOKEN)
    assert call("POST", "/api/session/login", {"code": code})[0] == 200
    assert call("POST", "/api/session/login", {"code": code})[0] == 401
    for bad in (None, "", 5, "x", TOKEN, create_sim_login_code("another_bridge_token_0123456789abcdefghi")):
        assert call("POST", "/api/session/login", {"code": bad})[0] in (400, 401, 429)


def test_expired_code_is_refused(monkeypatch):
    import sim_bridge_contracts as contracts

    code = create_sim_login_code(TOKEN)
    assert contracts.read_sim_login_code(code, TOKEN)
    monkeypatch.setattr(contracts.time, "time", lambda now=time.time(): now + contracts.SIM_LOGIN_SECONDS + 1)
    assert contracts.read_sim_login_code(code, TOKEN) is None


def test_sessions_expire_and_can_be_ended(monkeypatch):
    sys.path.insert(0, str(ROOT / "simulator"))
    try:
        from simulation import web_session
        from simulation.bridge_contracts import create_sim_login_code as code_for
    finally:
        sys.path.remove(str(ROOT / "simulator"))
    store, now = web_session.SimSessions(), time.time()
    first, second, third = (store.login(code_for(TOKEN), TOKEN) for _ in range(3))
    store.logout(first)
    assert store.role(first) is None and store.role(second) == store.role(third) == "operator"
    monkeypatch.setattr(web_session.time, "time", lambda: now + web_session.IDLE_SECONDS + 5)
    assert store.role(second) is None


def test_foreign_host_names_are_refused(session):
    assert call("GET", "/api/state", headers={**session, "Host": "evil.example:18766"})[0] == 400
    assert call("POST", "/api/sim_control", {}, {**session, "Host": "evil.example"})[0] == 400


def test_backend_still_reaches_the_simulator(monkeypatch):
    import main

    client = SimBridgeClient(f"http://127.0.0.1:{PORT}", token=TOKEN)
    monkeypatch.setattr(main, "SIM_BRIDGE_CLIENT", client)
    monkeypatch.setattr(main, "TRAFFIC_SIM_BASE", client.base_url)
    assert client.get_bridge_health()[0] == 200 if hasattr(client, "get_bridge_health") else True
    assert client.call("state")[0] == 200
    time.sleep(5.2)
    assert client.call("select_junction", {"int_id": "INT_B"})[0] == 200
    url = client.page_url()
    assert url.startswith(f"http://127.0.0.1:{PORT}/#login=") and TOKEN not in url


def test_link_endpoint_needs_a_session():
    from fastapi.testclient import TestClient

    import main
    import security_config

    client = TestClient(main.app)
    assert client.post("/api/simulator/link").status_code == 401
    answer = client.post("/api/simulator/link", headers={"X-API-Token": security_config.get_or_create_api_token()})
    assert answer.status_code == 200 and "#login=ufsim2." in answer.json()["url"]
