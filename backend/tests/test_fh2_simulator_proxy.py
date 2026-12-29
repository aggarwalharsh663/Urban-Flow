# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
FH-2: the way from the backend to the simulator. A small server stands in for a broken, slow or hostile simulator.
The last tests use the real simulator and the real page flow: browser session -> backend -> simulator.
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import main
import security_config
import session_auth
import sim_bridge_client
from sim_bridge_client import OPERATIONS, SimBridgeClient

ROOT = Path(__file__).resolve().parents[2]
KEY = "k" * 43
SECRET_PATH = "C:\\Users\\someone\\secret.txt"


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def go(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.seen.append((self.command, self.path, dict(self.headers), body))
        try:
            self.server.answer(self)
        except OSError:
            pass  # the client hung up, as it should

    do_GET = do_POST = go

    def send(self, body=b'{"ok": true}', status=200, kind="application/json", **headers):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def fake(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    server.daemon_threads = True
    server.seen, server.answer = [], lambda h: h.send()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = SimBridgeClient(f"http://127.0.0.1:{server.server_port}", timeout=0.4, token=KEY)
    monkeypatch.setattr(main, "SIM_BRIDGE_CLIENT", client)
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)
    server.client = client
    yield server
    server.shutdown()
    server.server_close()


def api(scopes=None) -> TestClient:
    token = security_config.generate_scoped_token(scopes) if scopes else security_config.get_or_create_api_token()
    return TestClient(main.app, headers={"X-API-Token": token}, raise_server_exceptions=False)


def decision(**changes):
    return {"schema_version": "1.0.0", "message_id": "m1", "junction_id": "INT_A", "approach": "NORTH", "proposed_phase": "GREEN",
            "proposed_green_duration": 10.0, "decision_reason": "test", "decision_timestamp": time.time(), **changes}


def platoon(**changes):
    now = time.time()
    return {"schema_version": "1.0.0", "message_id": "p1", "source_junction": "INT_A", "destination_junction": "INT_B", "release_time": now,
            "estimated_arrival_time": now + 9, "estimated_vehicle_count": 4, "estimated_speed_mps": 11.0, "travel_distance_m": 120, **changes}


def emergency(**changes):
    return {"schema_version": "1.0.0", "message_id": "e1", "emergency_id": "x1", "vehicle_type": "Ambulance", "source_junction": "INT_A",
            "destination_route": ["INT_A", "INT_B"], "approach": "NORTH", "estimated_arrival_time": time.time() + 6, "confidence": 0.9,
            "confirmation_status": "CONFIRMED", **changes}


POSTS = {
    "/api/simulator/corridor": lambda: {"num_junctions": 3},
    "/api/simulator/select_junction": lambda: {"int_id": "INT_A"},
    "/api/v1/bridge/signal-decision": decision,
    "/api/v1/bridge/platoon": platoon,
    "/api/v1/bridge/emergency": emergency,
    "/api/v1/bridge/control": lambda: {"action": "pause"},
    "/api/v1/corridor/scenario": lambda: {"scenario": "normal_city"},
    "/api/v1/corridor/control-mode": lambda: {"mode": "fixed"},
    "/api/v1/corridor/emergency/simulate": lambda: {"source_junction": "INT_A"},
}
GETS = ["/api/simulator/state", "/api/v1/bridge/health", "/api/v1/bridge/junctions", "/api/v1/bridge/metrics", "/api/v1/corridor/dashboard-state",
        "/api/v1/traffic-input/observations?source=simulation"]


# --- Who is calling ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", POSTS)
def test_requests_carry_the_key_and_no_invented_origin(fake, path):
    assert api().post(path, json=POSTS[path]()).status_code == 200
    _, _, headers, _ = fake.seen[-1]
    assert headers["X-UrbanFlow-Bridge-Token"] == KEY and "Origin" not in headers and "Referer" not in headers


def test_headers_of_the_browser_are_not_passed_on(fake):
    api().get("/api/simulator/state", headers={"X-UrbanFlow-Bridge-Token": "mine", "X-Evil": "1", "X-Forwarded-For": "1.2.3.4"})
    _, _, headers, _ = fake.seen[-1]
    assert headers["X-UrbanFlow-Bridge-Token"] == KEY and set(headers) == {"Host", "Accept-Encoding", "Accept", "Connection", "X-UrbanFlow-Bridge-Token"}


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_backend_key_does_not_sign_the_user_out(fake, status):
    fake.answer = lambda h: h.send(b'{"ok": false, "msg": "key SECRET-KEY is wrong"}', status)
    for path in POSTS:
        answer = api().post(path, json=POSTS[path]())
        assert answer.status_code in (200, 502) and "SECRET-KEY" not in answer.text, path
    assert api().get("/api/v1/bridge/metrics").status_code == 502
    assert api().get("/api/simulator/state").json()["connected"] is False


# --- Rights --------------------------------------------------------------------------------------------------------------
def test_strangers_and_readers_reach_nothing_that_changes(fake):
    for path in POSTS:
        assert TestClient(main.app).post(path, json=POSTS[path]()).status_code == 401
        assert api("read").post(path, json=POSTS[path]()).status_code == 403
        assert api("read").post(path, content=b"x" * 200_000).status_code == 403, "the body was looked at before the rights"
    for path in GETS:
        assert TestClient(main.app).get(path).status_code == 401
    assert fake.seen == []
    for path in GETS:
        assert api("read").get(path).status_code == 200, path
    assert {method for method, *_ in fake.seen} == {"GET"}


def test_a_reading_endpoint_cannot_change_anything_by_mistake(fake):
    reader = main.AuthContext("token", frozenset({"read"}))
    for name, op in OPERATIONS.items():
        assert op.scope == ("read" if op.method == "GET" else "inference:write"), name
        if op.method == "POST":
            with pytest.raises(main.HTTPException) as refusal:
                asyncio.run(main._proxy_sim_request(reader, name, {}))
            assert refusal.value.status_code == 403
    assert fake.seen == []


# --- What is sent ---------------------------------------------------------------------------------------------------------
def test_only_listed_operations(fake):
    for name in ("/api/state", "/api/export", "save_clips", "http://evil.example/", "", None, "STATE"):
        with pytest.raises(ValueError):
            fake.client.call(name)
    with pytest.raises(ValueError):
        fake.client.call("state", {"now": "a POST"})
    with pytest.raises(ValueError):
        fake.client.call("control")
    assert not {"/api/save_clips", "/api/export", "/api/clip_download", "/api/sumo_generate"} & {op.path for op in OPERATIONS.values()}
    for path in ("/api/simulator/export", "/api/simulator/state/../export", "/api/simulator/%2e%2e/export", "/api/v1/bridge/other"):
        assert api().post(path, json={}).status_code in (404, 405)
    assert fake.seen == []


BAD = {
    "/api/simulator/corridor": [{"evil": 1}, {"num_junctions": 5}, {"num_junctions": "3"}, {"spacing": "x"}, {"spacing": True}, {"force": "yes"},
                                {"custom_positions": {"INT_X": [0, 0]}}, {"custom_positions": {"INT_A": [0]}}, {"corridor_name": "x" * 121}],
    "/api/simulator/select_junction": [{}, {"int_id": "INT_Z"}, {"int_id": 1}, {"int_id": ["INT_A"]}, {"int_id": "INT_A", "path": "/api/export"}],
    "/api/v1/bridge/signal-decision": [{}, decision(junction_id=["INT_A"]), decision(junction_id="INT_Z"), decision(proposed_phase="BLUE"), decision(extra=1),
                                       decision(proposed_green_duration="10"), decision(proposed_green_duration=1e9), decision(decision_timestamp=5)],
    "/api/v1/bridge/platoon": [{}, platoon(extra=1), platoon(estimated_vehicle_count=-1), platoon(estimated_vehicle_count="4"), platoon(source_junction={})],
    "/api/v1/bridge/emergency": [{}, emergency(extra=1), emergency(destination_route=[["INT_A"]]), emergency(destination_route=["INT_A"] * 9), emergency(confidence=2)],
    "/api/v1/bridge/control": [{}, {"action": "format"}, {"action": 1}, {"action": None}, {"action": "pause", "x": 1}],
    "/api/v1/corridor/scenario": [{}, {"scenario": 1}, {"scenario": "../x"}, {"scenario": "x" * 65}, {"scenario": "a", "custom": {}}],
    "/api/v1/corridor/control-mode": [{}, {"mode": 1}, {"mode": "nonsense"}, {"mode": "fixed", "x": 1}],
    "/api/v1/corridor/emergency/simulate": [{"eta_seconds": "soon"}, {"eta_seconds": -1}, {"destination_route": "INT_A"}, {"destination_route": []}, {"x": 1}],
    "/api/v1/traffic-input/source": [{}, {"source": 1}, {"source": "satellite"}, {"source": "camera", "x": 1}],
    "/api/v1/traffic-input/camera": [{}, {"junction_id": 1, "approaches": {}}, {"junction_id": "INT_A", "approaches": {}, "x": 1}, {"junction_id": "INT_A", "approaches": 5}],
}


@pytest.mark.parametrize("path", BAD)
def test_bad_requests_stop_at_the_backend(fake, path):
    client = api()
    for body in BAD[path]:
        assert client.post(path, json=body).status_code == 400, body
    kind = {"Content-Type": "application/json"}
    for raw in (b"{bad", b"[1]", b'"text"', b"5", b"null", b'{"a": NaN}', b'{"a": Infinity}', b"\xff\xfe", b"[" * 60000):
        assert client.post(path, content=raw, headers=kind).status_code == 400, raw[:20]
    good = json.dumps(POSTS[path]() if path in POSTS else {"source": "camera"}).encode()
    for other in ("text/plain", "application/x-www-form-urlencoded", "application/jsonp", ""):
        assert client.post(path, content=good, headers={"Content-Type": other}).status_code == 415
    assert client.post(path, content=b'{"a":"' + b"x" * 65536 + b'"}', headers=kind).status_code == 413
    assert client.post(path, content=(b"x" * 1000 for _ in range(100)), headers=kind).status_code == 413  # no Content-Length
    assert fake.seen == []


def test_a_number_with_hundreds_of_digits_is_refused(fake):
    """The camera endpoint checks its counts itself and ended in an internal error."""
    def send(count):
        side = {"vehicle_count": count, "queue_length": 1, "average_speed": 5}
        return api().post("/api/v1/traffic-input/camera", json={"junction_id": "INT_A", "approaches": {d: side for d in ("NORTH", "SOUTH", "EAST", "WEST")}})
    refused = send(10**400)
    assert refused.status_code == 400 and "Invalid JSON" in refused.text
    assert send(10**400 * -1).status_code == 400
    assert send(3).status_code == 200


def test_an_unknown_scenario_changes_nothing(fake):
    before = main.GLOBAL_CORRIDOR_RUNTIME.scenario
    fake.answer = lambda h: h.send(b'{"ok": false, "msg": "scenario is not one of the allowed values"}', 400)
    answer = api().post("/api/v1/corridor/scenario", json={"scenario": "unknown"})
    assert answer.status_code == 400 and "allowed values" in answer.json()["detail"]
    assert main.GLOBAL_CORRIDOR_RUNTIME.scenario == before


# --- What comes back ------------------------------------------------------------------------------------------------------
def endless(h):
    h.send(b"{")
    for _ in range(2000):
        h.wfile.write(b" " * 1_000_000)
        h.server.sent = getattr(h.server, "sent", 0) + 1


def test_oversized_answers_are_not_read(fake):
    limit = sim_bridge_client.MAX_RESPONSE_BYTES
    fake.answer = endless
    assert fake.client.call("state")[0] == 502
    time.sleep(0.3)
    assert fake.sent < limit / 1_000_000 + 30, "far more than the limit was taken in"
    fake.answer = lambda h: h.send(b"{}", Content_Length=str(limit + 1))
    assert fake.client.call("state")[0] == 502
    padding = limit - len(b'{"a": ""}')
    fake.answer = lambda h: h.send(b'{"a": "' + b"x" * padding + b'"}')
    assert fake.client.call("state")[0] == 200
    fake.answer = lambda h: h.send(b'{"a": "' + b"x" * (padding + 1) + b'"}')
    assert fake.client.call("state")[0] == 502


@pytest.mark.parametrize("body, extra", [
    (b"<html>hello</html>", {"kind": "text/html"}), (b'{"ok": true}', {"kind": "text/html"}), (b"{broken", {}), (b"", {}), (b"[1, 2]", {}), (b"null", {}),
    (b'{"a": NaN}', {}), (b"\xff\xfe", {}), (b"[" * 100000, {}), (b"{}", {"status": 302, "Location": "http://evil.example/"}), (b"oops", {"status": 500, "kind": "text/plain"}),
    (b'{"ok": true}', {"Content_Length": "500"}),
])
def test_invalid_answers(fake, body, extra):
    fake.answer = lambda h: h.send(body, **extra)
    status, answer = fake.client.call("state")
    assert status in (502, 503) and set(answer) == {"ok", "connected", "msg"}
    assert api().get("/api/simulator/state").json()["connected"] is False
    assert api().get("/api/v1/bridge/metrics").status_code in (502, 503)
    assert api().get("/api/v1/corridor/dashboard-state").json()["simulator"]["state"] is None
    assert len({path for _, path, *_ in fake.seen}) <= 2, "a redirect was followed"


def test_a_server_that_does_not_speak_http(fake):
    fake.answer = lambda h: h.wfile.write(b"SSH-2.0-OpenSSH\r\n")
    assert fake.client.call("state")[0] == 503


@pytest.mark.parametrize("status, body", [
    (500, {"msg": "Traceback in " + SECRET_PATH}), (422, {"msg": "cannot open " + SECRET_PATH}), (422, {"msg": "/home/me/key"}), (400, {"msg": "a\nb"}),
    (409, {"msg": "x" * 5000}), (422, {"msg": {"path": SECRET_PATH}}), (503, {"msg": SECRET_PATH, "trace": SECRET_PATH}),
])
def test_internals_are_not_passed_on(fake, status, body):
    fake.answer = lambda h: h.send(json.dumps(body).encode(), status)
    for path in POSTS:
        text = api().post(path, json=POSTS[path]()).text
        assert "secret" not in text and "/home" not in text and "Traceback" not in text and len(text) < 3000, path
    assert "secret" not in api().get("/api/v1/bridge/health").text


def test_a_harmless_explanation_is_passed_on(fake):
    fake.answer = lambda h: h.send(b'{"ok": false, "msg": "Unsafe signal transition"}', 422)
    answer = api().post("/api/v1/bridge/signal-decision", json=decision())
    assert answer.status_code == 422 and answer.json()["detail"] == "Unsafe signal transition"


# --- Time ------------------------------------------------------------------------------------------------------------------
def trickle(h):
    h.send(b"{")
    for _ in range(100):
        h.wfile.write(b" ")
        h.wfile.flush()
        time.sleep(0.1)


@pytest.mark.parametrize("answer", [lambda h: time.sleep(5), trickle, lambda h: [h.wfile.write(b"HTTP/1.0 200 OK\r\n")] + [(h.wfile.write(b"A: b\r\n"), time.sleep(0.1)) for _ in range(80)]])
def test_slow_answers_end_in_time(fake, answer):
    fake.answer = answer
    started = time.monotonic()
    assert fake.client.call("state")[0] == 503
    assert time.monotonic() - started < fake.client.total_timeout + 0.6


def test_simulator_not_running(fake):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        fake.client.base_url = f"http://127.0.0.1:{s.getsockname()[1]}"  # bound, but nobody listens
        started = time.monotonic()
        assert api().post("/api/v1/bridge/control", json={"action": "pause"}).status_code == 503
        assert api().get("/api/simulator/state").json() == {"connected": False, "state": None, "msg": "Simulator unreachable"}
        assert api().get("/api/v1/corridor/dashboard-state").json()["bridge_health"]["status"] == "DISCONNECTED"
        assert api().post("/api/v1/corridor/scenario", json={"scenario": "normal_city"}).json()["simulator_synced"] is False
        assert time.monotonic() - started < 6


def test_a_slow_simulator_does_not_stop_the_backend(fake):
    fake.client.timeout, fake.client.total_timeout = 2.0, 2.0
    fake.answer = lambda h: (time.sleep(1.2), h.send())

    async def run():
        transport = httpx.ASGITransport(main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000", headers=dict(api().headers)) as client:
            slow = [asyncio.create_task(client.get("/api/simulator/state")) for _ in range(20)]
            await asyncio.sleep(0.2)
            started = time.monotonic()
            assert (await client.get("/api/health")).status_code == 200
            waited = time.monotonic() - started
            slow[0].cancel()
            answers = await asyncio.gather(*slow, return_exceptions=True)
            return waited, answers

    waited, answers = asyncio.run(run())
    assert waited < 0.6
    assert isinstance(answers[0], asyncio.CancelledError) and all(a.status_code == 200 for a in answers[1:])
    assert len(fake.seen) <= sim_bridge_client.MAX_PARALLEL, "more requests at once than allowed"
    fake.answer = lambda h: h.send()
    assert fake.client.call("state")[0] == 200, "a slot was not given back"


# --- The real simulator -----------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def simulator(tmp_path_factory):
    if not (ROOT / "simulator" / "main" / "game.py").is_file():
        pytest.skip("simulator add-on is not here")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "URBANFLOW_BRIDGE_TOKEN": KEY, "URBANFLOW_SIM_DATA_DIR": str(tmp_path_factory.mktemp("sim"))}
    process = subprocess.Popen([sys.executable, "-B", str(ROOT / "simulator" / "main" / "game.py"), "--port", str(port), "--no-browser"],
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    client = SimBridgeClient(f"http://127.0.0.1:{port}", timeout=3, token=KEY)
    try:
        for _ in range(120):
            if client.call("health")[0] == 200:
                break
            time.sleep(0.25)
        else:
            pytest.fail("the simulator did not start")
        yield client
    finally:
        process.kill()
        process.wait()


def test_the_real_simulator_wants_the_key(simulator):
    for headers in ({}, {"Origin": simulator.base_url}, {"X-UrbanFlow-Bridge-Token": "w" * 43}, {"X-UrbanFlow-Bridge-Token": ""}):
        for method, path in {(op.method, op.path) for op in OPERATIONS.values()}:
            answer = httpx.request(method, simulator.base_url + path, headers=headers, json={} if method == "POST" else None)
            assert answer.status_code in (401, 429), (path, headers)
    for token in ("", "w" * 43):
        assert SimBridgeClient(simulator.base_url, timeout=3, token=token).call("control", {"action": "pause"})[0] in (401, 429)


def test_from_the_signed_in_page_to_the_simulator_and_back(simulator, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "SIM_BRIDGE_CLIENT", simulator)
    monkeypatch.setattr(main, "SESSIONS", session_auth.SessionStore(tmp_path / "s.sqlite3"))
    session_id, proof = main.SESSIONS.create()
    page = TestClient(main.app, base_url="http://127.0.0.1:8000", headers={
        "Cookie": f"{main.SESSION_COOKIE}={session_id}", "X-UF-Session": proof, "Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"})
    assert page.post("/api/v1/bridge/control", json={"action": "pause"}).status_code == 200
    time.sleep(0.4)
    state = page.get("/api/simulator/state")
    assert state.json()["connected"] and len(state.content) < sim_bridge_client.MAX_RESPONSE_BYTES / 4
    forged = page.post("/api/v1/bridge/control", json={"action": "resume"}, headers={"Origin": "https://evil.example"})
    assert forged.status_code == 403
    assert page.post("/api/simulator/select_junction", json={"int_id": "INT_C"}).json()["selected_junction"] == "INT_C"
    assert page.post("/api/v1/corridor/scenario", json={"scenario": "heavy_cross"}).json()["simulator_synced"]
    assert page.post("/api/v1/corridor/scenario", json={"scenario": "not_there"}).status_code == 400
    assert page.post("/api/v1/bridge/platoon", json=platoon()).status_code == 200
    assert page.post("/api/v1/corridor/emergency/simulate").json()["simulator_forwarded"]
    assert page.post("/api/v1/bridge/control", json={"action": "resume"}).status_code == 200
    dashboard = page.get("/api/v1/corridor/dashboard-state")
    assert dashboard.json()["simulator"]["connected"]
    for answer in (state, dashboard, page.get("/api/v1/bridge/health"), page.get("/api/v1/bridge/metrics")):
        assert answer.status_code == 200 and KEY not in answer.text and str(ROOT) not in answer.text


def test_the_page_never_gets_the_key():
    built = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in (ROOT / "frontend" / "src").rglob("*.js*"))
    assert "Bridge-Token" not in built
