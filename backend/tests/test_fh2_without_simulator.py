# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""FH-2 without the simulator add-on: its addresses check everything as usual, and nothing is sent to any other program."""
import socket
import threading

import pytest
from fastapi.testclient import TestClient

import main
import security_config

READ = ["/api/v1/bridge/health", "/api/v1/bridge/junctions", "/api/v1/bridge/metrics", "/api/v1/corridor/dashboard-state"]
CHANGE = {
    "/api/simulator/corridor": {"num_junctions": 3},
    "/api/simulator/select_junction": {"int_id": "INT_A"},
    "/api/v1/bridge/control": {"action": "pause"},
    "/api/v1/corridor/scenario": {"scenario": "normal_city"},
    "/api/v1/corridor/control-mode": {"mode": "fixed"},
    "/api/v1/corridor/emergency/simulate": {},
    "/api/v1/traffic-input/source": {"source": "camera"},
}


@pytest.fixture
def contacts(monkeypatch):
    """Another program that uses the port of the simulator. The list of its visitors must stay empty."""
    seen, server = [], socket.create_server(("127.0.0.1", 0))

    def accept():
        while True:
            try:
                visitor, address = server.accept()
            except OSError:
                return
            seen.append(address)
            visitor.close()

    threading.Thread(target=accept, daemon=True).start()
    monkeypatch.setattr(main, "TRAFFIC_SIM_BASE", f"http://127.0.0.1:{server.getsockname()[1]}")
    for name in ("SIM_BRIDGE_CLIENT", "GLOBAL_TRAFFIC_INPUT", "GLOBAL_CORRIDOR_RUNTIME"):
        monkeypatch.setattr(main, name, main._AddOnMissing())
    monkeypatch.setattr(main, "SIM_OPERATIONS", {})
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)
    yield seen
    server.close()


def api(scope=None):
    token = security_config.generate_scoped_token(scope) if scope else security_config.get_or_create_api_token()
    return TestClient(main.app, headers={"X-API-Token": token}, raise_server_exceptions=False)


def test_answers_without_the_add_on(contacts):
    state = api().get("/api/simulator/state")
    assert state.status_code == 200 and state.json()["connected"] is False and state.json()["state"] is None
    for path in READ:
        assert api().get(path).status_code == 503, path
    for path, body in CHANGE.items():
        assert api().post(path, json=body).status_code == 503, path
    assert api().post("/api/simulator/link").status_code == 503
    assert contacts == []


@pytest.mark.parametrize("path", CHANGE)
def test_bad_requests_and_missing_rights(contacts, path):
    json_type = {"Content-Type": "application/json"}
    assert TestClient(main.app).post(path, json=CHANGE[path]).status_code == 401
    assert api("read").post(path, json=CHANGE[path]).status_code == 403
    assert api().post(path, json={**CHANGE[path], "evil": 1}).status_code == 400
    assert api().post(path, content=b"{bad", headers=json_type).status_code == 400
    assert api().post(path, content=b'{"a": NaN}', headers=json_type).status_code == 400
    assert api().post(path, content=b"{}", headers={"Content-Type": "text/plain"}).status_code == 415
    assert api().post(path, json={"evil": "x" * 70_000}).status_code == 413
    assert contacts == []
