# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""FH-1: the legacy simulator API on port 8765 answered everybody."""

import base64
import http.client
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sim_bridge_contracts import create_sim_login_code

ROOT = Path(__file__).resolve().parents[2]
SIM_DIR = ROOT / "simulator"
TOKEN = "fh1_test_bridge_token_0123456789abcdefghijk"
PORT = 18767
if not (SIM_DIR / "main" / "game.py").is_file():
    pytest.skip("The corridor simulator is not part of this copy", allow_module_level=True)

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\0" * 200
WEBM = b"\x1aE\xdf\xa3" + b"\0" * 200
HUGE = 10**400
b64 = lambda data: base64.b64encode(data).decode()


class Sim:
    def __init__(self, data_dir):
        self.data = data_dir
        self.clips = data_dir / "clips"

    def raw(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        connection.request(method, path, data, {"Content-Type": "application/json", **(headers or {})})
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def call(self, method, path, body=None, headers=None, wait=True):
        """Waits when the rate limit is hit, so that tests do not disturb each other."""
        for _ in range(60):
            status, _, raw = self.raw(method, path, body, headers)
            if status != 429 or not wait:
                break
            time.sleep(0.5)
        return status, json.loads(raw)

    def login(self, role="operator"):
        status, body = self.call("POST", "/api/session/login", {"code": create_sim_login_code(TOKEN, role)})
        assert status == 200 and body["role"] == role
        return {"X-UF-Sim-Session": body["session"]}

    def folders(self):
        return sorted(p.name for p in self.clips.iterdir()) if self.clips.is_dir() else []


@pytest.fixture(scope="module")
def sim(tmp_path_factory):
    data = tmp_path_factory.mktemp("simdata")
    process = subprocess.Popen(
        [sys.executable, "-B", str(SIM_DIR / "main" / "game.py"), "--no-browser", "--port", str(PORT)],
        cwd=str(SIM_DIR), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={
            **os.environ, "URBANFLOW_BRIDGE_TOKEN": TOKEN, "URBANFLOW_SIM_DATA_DIR": str(data),
            "URBANFLOW_SIM_CLIPS_MAX_COUNT": "4", "URBANFLOW_SIM_CLIPS_MAX_MB": "10",
        },
    )
    s = Sim(data)
    try:
        for _ in range(60):
            assert process.poll() is None, "the simulator did not start"
            try:
                if s.raw("GET", "/")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        time.sleep(0.5)
        yield s
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.fixture(scope="module")
def operator(sim):
    return sim.login()


@pytest.fixture(scope="module")
def viewer(sim):
    return sim.login("viewer")


BRIDGE = {"X-UrbanFlow-Bridge-Token": TOKEN}


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    """The server module itself, to read its endpoint table."""
    old = {k: os.environ.get(k) for k in ("URBANFLOW_BRIDGE_TOKEN", "URBANFLOW_SIM_DATA_DIR")}
    os.environ["URBANFLOW_BRIDGE_TOKEN"], os.environ["URBANFLOW_SIM_DATA_DIR"] = TOKEN, str(tmp_path_factory.mktemp("table"))
    sys.path.insert(0, str(SIM_DIR))
    try:
        spec = importlib.util.spec_from_file_location("fh1_game", SIM_DIR / "main" / "game.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["fh1_game"] = module
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path.remove(str(SIM_DIR))
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


# --- The audit's attacks --------------------------------------------------------

@pytest.mark.parametrize("method,path,body", [
    ("GET", "/api/state", None),
    ("POST", "/api/signal_manual", {"int_id": "INT_B", "action": "ALL_RED"}),
    ("POST", "/api/scenario", {"scenario": "traffic_jam"}),
    ("POST", "/api/save_clips", {"format": "mp4", "north": b64(MP4)}),
    ("GET", "/api/sumo_status", None),
])
@pytest.mark.parametrize("headers", [
    {},
    {"Origin": f"http://127.0.0.1:{PORT}"},
    {"Origin": "http://127.0.0.1:8000"},
    {"Origin": "app://urbanflow"},
    {"Referer": f"http://127.0.0.1:{PORT}/"},
    {"X-UF-Sim-Session": "a" * 43},
    {"X-UrbanFlow-Bridge-Token": "wrong_bridge_token_0123456789abcdefghijkl"},
    {"Authorization": "Bearer wrong_bridge_token_0123456789abcdefghijkl"},
    {"Authorization": "Basic YWRtaW46YWRtaW4="},
    {"Cookie": f"session={TOKEN}; uf_session={TOKEN}"},
    {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"},
])
def test_audit_attacks_fail(sim, operator, method, path, body, headers):
    before = sim.call("GET", "/api/state", headers=operator)[1]
    folders = sim.folders()
    status, answer = sim.call(method, path, body, headers)
    assert status in (401, 403)
    assert set(answer) == {"ok", "error", "msg"} and answer["ok"] is False
    after = sim.call("GET", "/api/state", headers=operator)[1]
    assert after["scenario"] == before["scenario"] and after["sim_time"] >= before["sim_time"]
    assert not any("Manual override" in e["msg"] for e in after["event_log"])
    assert sim.folders() == folders


def test_every_endpoint_checks_the_right_itself(sim, game, viewer, operator):
    """Goes through the real table, so an endpoint added later is covered automatically."""
    assert len(game.ENDPOINTS) == 24
    who = {"viewer": viewer, "operator": operator, "backend": BRIDGE}
    for (method, path), endpoint in game.ENDPOINTS.items():
        assert endpoint.right in {game.VIEW, game.CONTROL, game.FILES, game.BRIDGE, game.SIGNED_IN, game.PUBLIC}
        if endpoint.right == game.PUBLIC:
            assert path == "/api/session/login"
            continue
        assert sim.call(method, path, {} if method == "POST" else None)[0] == 401, path
        for role, headers in who.items():
            if endpoint.right != game.SIGNED_IN and endpoint.right not in game.ROLE_RIGHTS[role]:
                status, answer = sim.call(method, path, {} if method == "POST" else None, headers)
                assert status == 403 and answer["error"] == "forbidden", (role, path)


def test_roles_are_as_small_as_intended(game):
    assert game.ROLE_RIGHTS == {
        "viewer": {"view"}, "operator": {"view", "control", "files"}, "backend": {"view", "control", "bridge"},
    }


def test_source_has_no_endpoint_outside_the_table(game):
    source = (SIM_DIR / "main" / "game.py").read_text(encoding="utf-8")
    listed = {path for _, path in game.ENDPOINTS}
    assert set(re.findall(r'"(/api/[\w/-]+)"', source)) <= listed
    handlers = set(re.findall(r"def (_(?:api|bridge|session)_\w+)\(self, body", source))
    assert handlers == {e.handler for e in game.ENDPOINTS.values()}


@pytest.mark.parametrize("path", [
    "//api/state", "/api/state/", "/api//state", "/API/state", "/Api/State", "/./api/state", "/api/../api/state", "/api%2Fstate",
    "/%61pi/state", "/api/state;x", "/api/state%00", "/api/state.json", "/api", "/api/", "/api/v1/state", "http://127.0.0.1/api/state",
    "/api/v1/bridge/", "/state", "/js/../api/state",
])
def test_no_alternative_address(sim, path):
    for _ in range(20):
        status, _, raw = sim.raw("GET", path)
        assert b"signals" not in raw
        if status != 429:  # requests without credentials are limited (UF-09)
            break
        time.sleep(0.5)
    assert status in (400, 401, 404)


def test_requests_without_credentials_are_limited_but_a_signed_in_user_is_not(sim, operator):
    codes = [sim.raw("GET", "/api/state", headers={"X-UF-Sim-Session": "a" * 43, "X-Forwarded-For": f"10.0.0.{i}"})[0] for i in range(45)]
    assert set(codes) == {401, 429} and codes[-1] == 429 and codes.count(401) <= 30
    assert sim.raw("GET", "/api/state", headers=operator)[0] == 200


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE", "FOO"])
def test_other_methods_reach_nothing(sim, method):
    status, headers, raw = sim.raw(method, "/api/state", headers=BRIDGE)
    assert status == 405 and b"signals" not in raw


def test_wrong_method_for_a_known_address(sim, operator):
    assert sim.call("GET", "/api/scenario", headers=operator)[0] == 404
    assert sim.call("POST", "/api/state", {}, operator)[0] == 404


def test_viewer_cannot_become_operator(sim):
    code = create_sim_login_code(TOKEN, "viewer")
    assert sim.call("POST", "/api/session/login", {"code": code.replace(".viewer.", ".operator.")})[0] == 401
    assert sim.call("POST", "/api/session/login", {"code": code, "role": "operator"})[0] == 400


def test_refused_before_the_body_is_read(sim):
    """A stranger announces 90 MB and gets the answer without sending them."""
    with socket.create_connection(("127.0.0.1", PORT), timeout=10) as s:
        s.sendall(f"POST /api/save_clips HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nContent-Length: 90000000\r\n\r\n".encode())
        started = time.time()
        assert s.recv(200).split()[1] in (b"401", b"429")  # 429: the limit for requests without credentials (UF-09)
        assert time.time() - started < 3


# --- Host names -------------------------------------------------------------------

@pytest.mark.parametrize("host", ["evil.example", f"evil.example:{PORT}", "127.0.0.1", "127.0.0.1:80", f"127.0.0.1.evil.example:{PORT}", f"0.0.0.0:{PORT}", ""])
def test_unknown_hosts_are_refused(sim, operator, host):
    for path in ("/", "/api/state"):
        assert sim.call("GET", path, headers={**operator, "Host": host})[0] == 400


def test_foreign_page_cannot_use_a_valid_session(sim, operator):
    for origin in ("https://evil.example", "null", "http://127.0.0.1:9999", f"http://127.0.0.1.evil.example:{PORT}"):
        assert sim.call("POST", "/api/sim_control", {"paused": False}, {**operator, "Origin": origin})[0] == 403


# --- Input checks -------------------------------------------------------------------

BAD = [
    ("/api/scenario", {"scenario": "../../etc/passwd"}), ("/api/scenario", {"scenario": 5}), ("/api/scenario", {"x": 1}),
    ("/api/scenario", {"scenario": "custom", "custom": []}),
    ("/api/scenario", {"scenario": "custom", "custom": {"rates": {"NORTH": {"CAR": "many"}}}}),
    ("/api/scenario", {"scenario": "custom", "custom": {"rates": {"UP": {"CAR": 1}}}}),
    ("/api/scenario", {"scenario": "custom", "custom": {"emergency": {"count": True}}}),
    ("/api/scenario", {"scenario": "custom", "custom": {"custom_positions": {"INT_A": [0]}}}),
    ("/api/signal_mode", {"mode": "off"}), ("/api/signal_mode", {"fixed": {"ns_green": -1}}), ("/api/signal_mode", {"fixed": {"_timer": 1}}),
    ("/api/signal_manual", {}), ("/api/signal_manual", {"int_id": "INT_Z", "action": "ALL_RED"}),
    ("/api/signal_manual", {"action": "__init__"}), ("/api/signal_manual", {"movement": "NORTH_THRU", "color": "BLUE"}),
    ("/api/signal_manual", {"movement": 7}),
    ("/api/generator", {"preset": 5}), ("/api/generator", {"preset": "unknown"}), ("/api/generator", {"enabled": "yes"}), ("/api/generator", {"rates": []}),
    ("/api/corridor", {"num_junctions": 9}), ("/api/corridor", {"spacing": 1}), ("/api/corridor", {"spacing": "120"}),
    ("/api/corridor", {"custom_positions": {"INT_A": [99999, 0]}}), ("/api/corridor", {"road_mapping": ["x"] * 5000}),
    ("/api/corridor", {"corridor_name": "x" * 5000}),
    ("/api/select_junction", {}), ("/api/select_junction", {"int_id": ["INT_A"]}),
    ("/api/spawn_emergency", {"subtype": "Tank"}), ("/api/spawn_emergency", {"turn": "UTURN"}),
    ("/api/sim_control", {"speed_mult": "fast"}), ("/api/sim_control", {"paused": 1}), ("/api/sim_control", {"replay": "seek", "idx": -1}),
    ("/api/sim_control", {"time_of_day": 99}), ("/api/export", {"path": "C:/x"}), ("/api/sumo_generate", {"dir": "/tmp"}),
    ("/api/save_clips", {}), ("/api/save_clips", {"format": "mp4", "north": "data:video/mp4;base64,"}), ("/api/save_clips", {"format": "exe", "north": "AA=="}), ("/api/save_clips", {"format": "mp4", "north": "***"}),
    ("/api/save_clips", {"format": "mp4", "north": b64(b"MZ not a video" * 5)}), ("/api/save_clips", {"format": "mp4", "north": b64(WEBM)}),
    ("/api/save_clips", {"format": "mp4", "../evil": b64(MP4)}), ("/api/save_clips", {"format": "mp4", "north": b64(MP4), "clip_name": "../evil"}),
    ("/api/save_clips", {"format": "mp4", "north": b64(MP4), "telemetry": {}}), ("/api/save_clips", {"format": "mp4", "north": b64(MP4), "telemetry": [{}] * 20001}),
]


@pytest.mark.parametrize("path,body", BAD)
def test_invalid_payloads_are_refused(sim, operator, path, body):
    folders = sim.folders()
    status, answer = sim.call("POST", path, body, operator)
    assert status == 400 and answer["error"] == "invalid_request" and set(answer) == {"ok", "error", "msg"}
    for secret in ("evil", "passwd", "Traceback", "simulator", str(ROOT)):
        assert secret not in answer["msg"]
    assert sim.folders() == folders


@pytest.mark.parametrize("raw,status", [
    (b"{", 400), (b"[]", 400), (b'"x"', 400), (b"\xff\xfe", 400), (b'{"speed_mult": NaN}', 400), (b'{"speed_mult": Infinity}', 400),
    (b'{"a":' * 5000 + b"1" + b"}" * 5000, 400), (b'{"paused": true, "x": "' + b"a" * 70000 + b'"}', 413),
])
def test_broken_json_is_refused(sim, operator, raw, status):
    assert sim.call("POST", "/api/sim_control", raw, operator)[0] == status


@pytest.mark.parametrize("path,body", [
    ("/api/sim_control", {"speed_mult": HUGE}), ("/api/sim_control", {"idx": -HUGE}), ("/api/signal_mode", {"fixed": {"ns_green": HUGE}}),
    ("/api/generator", {"rates": {"NORTH": {"CAR": HUGE}}}), ("/api/corridor", {"spacing": HUGE}),
    ("/api/corridor", {"custom_positions": {"INT_A": [HUGE, 0]}}), ("/api/corridor", {"road_mapping": {"a": HUGE}}),
    ("/api/save_clips", {"telemetry": [{"t": HUGE}]}),
])
def test_numbers_with_hundreds_of_digits_are_refused(sim, operator, path, body):
    """They passed the type check and then ended in an internal error."""
    status, answer = sim.call("POST", path, body, operator)
    assert (status, answer["error"]) == (400, "invalid_request")


@pytest.mark.parametrize("field", ["proposed_green_duration", "decision_timestamp"])
def test_the_same_in_an_otherwise_correct_bridge_message(sim, field):
    message = {
        "schema_version": "1.0.0", "message_id": f"m_{field}", "junction_id": "INT_A", "approach": "NORTH", "proposed_phase": "NS_GREEN",
        "proposed_green_duration": 20, "decision_reason": "test", "decision_timestamp": time.time(),
    }
    path = "/api/v1/bridge/signal-decision"
    assert sim.call("POST", path, {**message, field: HUGE}, BRIDGE)[0] == 400
    assert sim.call("POST", path, message, BRIDGE)[0] < 500


@pytest.mark.parametrize("length", ["-1", "abc", "1e3", "99999999999999999999"])
def test_broken_content_length_is_refused(sim, length):
    with socket.create_connection(("127.0.0.1", PORT), timeout=10) as s:
        s.sendall(f"POST /api/sim_control HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nX-UrbanFlow-Bridge-Token: {TOKEN}\r\nContent-Length: {length}\r\n\r\n".encode())
        assert b" 400 " in s.recv(200)


# --- Files -----------------------------------------------------------------------------

@pytest.mark.parametrize("clip,name", [
    ("../../main", "game.py"), ("..", "north.mp4"), ("clip_20260101_000000/../..", "north.mp4"), ("clip_20260101_000000", "../../secret.mp4"),
    ("clip_20260101_000000", "telemetry.json"), ("C:", "north.mp4"), ("clip_20260101_000000\0", "north.mp4"), ("", ""),
])
def test_downloads_cannot_leave_the_clip_folder(sim, operator, clip, name):
    from urllib.parse import quote

    (sim.data / "secret.mp4").write_bytes(b"secret")
    status, answer = sim.call("GET", f"/api/clip_download?clip={quote(clip, safe='')}&file={quote(name, safe='')}", headers=operator)
    assert status == 404 and answer["msg"] == "Clip not found"


@pytest.mark.parametrize("path", [
    "/../main/game.py", "/..%2fmain%2fgame.py", "/%2e%2e/main/game.py", "/js/../../main/game.py", "/..\\main\\game.py", "/C:/Windows/win.ini",
    "//127.0.0.1/c$/x.js", "/js", "/js/", "/.env", "/js/app.js::$DATA", "/../data/secret.mp4",
])
def test_page_files_cannot_leave_the_web_folder(sim, path):
    status, _, raw = sim.raw("GET", path)
    assert status in (400, 401, 404) and b"TrafficSimulator" not in raw


def test_recordings_are_stored_safely_and_limited(sim, operator, viewer):
    body = {"format": "mp4", "north": "data:video/mp4;base64," + b64(MP4), "south": b64(MP4), "east": None, "west": "data:video/mp4;codecs=avc1;base64,", "telemetry": [{"sim_time": 1.5, "signal_phase": "x"}]}
    assert sim.call("POST", "/api/save_clips", body, viewer)[0] == 403
    assert sim.call("POST", "/api/save_clips", body, BRIDGE)[0] == 403
    status, answer = sim.call("POST", "/api/save_clips", body, operator)
    assert status == 200 and answer["files"] == ["north.mp4", "south.mp4", "telemetry.json"] and set(answer) == {"ok", "clip_name", "files", "urls"}
    assert re.fullmatch(r"clip_\d{8}_\d{6}_[0-9a-f]{8}", answer["clip_name"])
    assert sorted(p.name for p in (sim.clips / answer["clip_name"]).iterdir()) == ["north.mp4", "south.mp4", "telemetry.json"]
    status, headers, raw = sim.raw("GET", answer["urls"]["north"], headers=operator)
    assert status == 200 and raw == MP4 and headers["Content-Type"] == "video/mp4"
    assert sim.raw("GET", answer["urls"]["north"])[0] == 401
    assert sim.raw("GET", answer["urls"]["north"], headers=viewer)[0] == 403

    # too large in total: 10 MB is the limit of this test server
    big = {"format": "mp4", "north": b64(MP4 + b"\0" * (11 * 1024 * 1024))}
    folders = sim.folders()
    status, refused = sim.call("POST", "/api/save_clips", big, operator)
    assert status == 507 and refused["error"] == "storage_full" and sim.folders() == folders

    # too many: 4 is the limit of this test server
    results = [sim.call("POST", "/api/save_clips", {"format": "mp4", "north": b64(MP4)}, operator)[0] for _ in range(5)]
    assert results.count(200) == 3 and results[-1] == 507 and len(sim.folders()) == 4

    # the first recording is still there: nothing recent is ever deleted to make room
    assert answer["clip_name"] in sim.folders()
    # old recordings expire; folders that are not recordings stay
    old, own = sim.clips / answer["clip_name"], sim.clips / "my holiday"
    own.mkdir()
    for folder in (old, own):
        os.utime(folder, (time.time() - 40 * 86400,) * 2)
    assert sim.call("POST", "/api/save_clips", {"format": "mp4", "north": b64(MP4)}, operator)[0] == 200
    assert not old.exists() and own.exists()


def test_refused_large_upload_still_gets_its_answer(sim, operator, viewer):
    """The reason must arrive even though the server does not process the 20 MB."""
    big = {"format": "mp4", "north": b64(MP4 + b"\0" * (15 * 1024 * 1024))}
    assert sim.raw("POST", "/api/save_clips", big, viewer)[0] == 403
    assert {sim.raw("POST", "/api/save_clips", big, operator)[0] for _ in range(6)} <= {429, 503, 507}


def test_single_clip_and_request_size_limits(sim, operator, game):
    assert game.MAX_SINGLE_CLIP_BYTES == 30 * 1024 * 1024 and game.MAX_CLIP_JSON_BYTES == 100 * 1024 * 1024
    with socket.create_connection(("127.0.0.1", PORT), timeout=10) as s:
        session = operator["X-UF-Sim-Session"]
        s.sendall(f"POST /api/save_clips HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nX-UF-Sim-Session: {session}\r\nContent-Length: 104857601\r\n\r\n".encode())
        answer = s.recv(200)
        assert b" 413 " in answer or b" 429 " in answer
    with pytest.raises(game.schemas.SchemaError):
        game.schemas.clips(100)({"format": "mp4", "north": "a" * 101}, "Request")


# --- Nothing internal in answers ---------------------------------------------------------

def test_no_paths_or_versions_in_any_answer(sim, operator):
    seen = []
    for method, path, body in (
        ("GET", "/api/sumo_status", None), ("GET", "/api/state", None), ("GET", "/api/scenarios", None),
        ("POST", "/api/export", {}), ("POST", "/api/sumo_generate", {}), ("GET", "/api/nothing", None), ("GET", "/nothing.js", None),
    ):
        for _ in range(40):
            status, headers, raw = sim.raw(method, path, body, operator)
            if status != 429:
                break
            time.sleep(0.5)
        assert status in (200, 404), path
        seen.append(raw.decode() + str(headers))
    everything = "\n".join(seen)
    assert "sumo_bin" not in everything and "config_path" not in everything and "csv_path" not in everything
    assert not re.search(r"[A-Za-z]:\\\\|/home/|/Users/|Program Files|AppData|Python/", everything)
    assert str(sim.data) not in everything and TOKEN not in everything
    assert (sim.data / "results" / "results.csv").is_file() and (sim.data / "sumo" / "corridor.sumocfg").is_file()


def test_unexpected_errors_stay_inside(game, monkeypatch):
    import threading
    from http.server import ThreadingHTTPServer

    def broken():
        raise RuntimeError("secret detail in C:\\private")

    class Broken:
        cached_state_json = b""
        get_state = staticmethod(broken)

    monkeypatch.setattr(game, "SIM", Broken())
    server = ThreadingHTTPServer(("127.0.0.1", 0), game.GameHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        c.request("GET", "/api/state", headers=BRIDGE)
        r = c.getresponse()
        assert r.status == 500 and json.loads(r.read()) == {"ok": False, "error": "internal_error", "msg": "Internal error"}
    finally:
        server.shutdown()
        server.server_close()


# --- Everything that worked still works -----------------------------------------------------

def test_page_controls_still_work(sim, operator, viewer):
    state = lambda: sim.call("GET", "/api/state", headers=viewer)[1]
    do = lambda path, body: sim.call("POST", path, body, operator)
    scenarios = sim.call("GET", "/api/scenarios", headers=viewer)[1]["scenarios"]
    for name in scenarios:
        assert do("/api/scenario", {"scenario": name})[0] == 200, name
    assert do("/api/scenario", {"scenario": "custom", "custom": {
        "signal_mode": "coordinated", "emergency": {"subtype": "Fire Truck", "count": 2, "direction": "EAST"},
        "rates": {d: {"CAR": 40, "BIKE": 20, "TRUCK": 8, "BUS": 4, "EMERGENCY": 0} for d in ("NORTH", "SOUTH", "EAST", "WEST")},
    }})[0] == 200
    assert do("/api/scenario", {"scenario": "custom", "custom": {"signal_mode": "fixed", "rates": {}, "emergency": None}})[0] == 200
    time.sleep(0.3)
    assert state()["scenario"] == "custom" and state()["vehicles"] is not None
    assert do("/api/signal_mode", {"mode": "coordinated"})[1]["mode"] == "coordinated"
    assert do("/api/signal_mode", {"fixed": {"ns_green": 15, "ew_green": 15, "yellow": 3}, "coordinated": {"offset": 8.5, "cycle_length": 54}})[0] == 200
    for action in ("NS_GREEN", "EW_GREEN", "NS_LEFT", "EW_LEFT", "ALL_RED"):
        assert do("/api/signal_manual", {"int_id": "INT_B", "action": action})[1]["ok"]
    assert do("/api/signal_manual", {"int_id": "INT_B", "movement": "NORTH_THRU", "color": "GREEN"})[1]["ok"]
    time.sleep(0.2)
    assert state()["signals"]["INT_B"]["states"]["NORTH_THRU"] == "GREEN"
    blocked = do("/api/signal_manual", {"int_id": "INT_B", "movement": "EAST_THRU", "color": "GREEN"})[1]
    assert blocked["ok"] is False and "Conflict" in blocked["msg"]
    assert do("/api/signal_manual", {"int_id": "INT_B", "action": "RESUME_AUTO"})[1]["ok"]
    for preset in ("low", "normal", "heavy", "extreme"):
        assert do("/api/generator", {"preset": preset})[1]["generator"]["preset"] == preset
    assert do("/api/generator", {"rates": {"NORTH": {"CAR": 77}}})[1]["generator"]["rates"]["NORTH"]["CAR"] == 77
    for enabled in (False, True):
        assert do("/api/generator", {"enabled": enabled})[1]["generator"]["enabled"] is enabled
    for body in ({"speed_mult": 0.5}, {"speed_mult": 10}, {"paused": True}, {"paused": False}, {"time_of_day": 22.0}, {"weather": "rain"},
                 {"replay": "start"}, {"replay": "seek", "idx": 0}, {"replay": "stop", "paused": False}, {"restart": True}):
        assert do("/api/sim_control", body)[1] == {"ok": True}
    assert do("/api/spawn_emergency", {"subtype": "Ambulance", "approach": "SOUTH", "turn": "STRAIGHT"})[0] == 200
    assert do("/api/select_junction", {"int_id": "INT_C"})[1]["selected_junction"] == "INT_C"
    assert do("/api/signal_mode", {"mode": "fixed"})[0] == 200


def test_backend_still_controls_the_corridor(sim, monkeypatch):
    import main
    from fastapi.testclient import TestClient

    import security_config
    from sim_bridge_client import SimBridgeClient

    client = SimBridgeClient(f"http://127.0.0.1:{PORT}", token=TOKEN)
    monkeypatch.setattr(main, "SIM_BRIDGE_CLIENT", client)
    monkeypatch.setattr(main, "TRAFFIC_SIM_BASE", client.base_url)
    api = TestClient(main.app, headers={"X-API-Token": security_config.get_or_create_api_token()})

    def ok(method, path, **kw):
        for _ in range(30):
            r = api.request(method, path, **kw)
            if r.status_code != 429 and "Too many" not in r.text:
                break
            time.sleep(0.5)
        assert r.status_code == 200, (path, r.text)
        return r.json()

    assert ok("GET", "/api/simulator/state")["connected"]
    # exactly what the map page sends (corridorBridge.js)
    payload = {
        "corridor_name": "Test", "num_junctions": 3, "spacing": 121.5, "scale_meters_per_unit": 4.5, "corridor_order": ["INT_A", "INT_B", "INT_C"],
        "custom_positions": {"INT_A": [0.0, -120.0], "INT_B": [0.0, 0], "INT_C": [0.0, 122.25]},
        "junction_mapping": {"map_to_sim": {"J1": "INT_A"}, "sim_to_map": {"INT_A": "J1"}}, "approach_mapping": {"INT_A": ["NORTH", "SOUTH"]},
        "road_mapping": [{"map_road_id": "R1", "sim_road_id": None, "map_distance_meters": 540.2, "direction": "SOUTHBOUND", "estimated_speed_mps": 11}],
        "force": True,
    }
    assert ok("POST", "/api/simulator/corridor", json=payload)["corridor"]["num_junctions"] == 3
    time.sleep(0.3)
    assert api.post("/api/simulator/corridor", json={**payload, "force": False}).status_code == 409
    assert ok("POST", "/api/simulator/corridor", json={**payload, "num_junctions": 4, "custom_positions": None})["corridor"]["num_junctions"] == 4
    assert ok("POST", "/api/simulator/select_junction", json={"int_id": "INT_A"})["selected_junction"] == "INT_A"
    assert ok("POST", "/api/v1/corridor/scenario", json={"scenario": "vit_vellore_campus"})["simulator_synced"]
    assert ok("POST", "/api/v1/corridor/control-mode", json={"mode": "fixed"})["simulator_signal_mode"] == "fixed"
    assert ok("GET", "/api/v1/bridge/junctions") and ok("GET", "/api/v1/bridge/metrics") and ok("GET", "/api/v1/corridor/dashboard-state")
    for action in ("pause", "resume"):
        assert ok("POST", "/api/v1/bridge/control", json={"action": action})
    link = ok("POST", "/api/simulator/link")
    assert link["role"] == "operator"
    reader = TestClient(main.app, headers={"X-API-Token": security_config.generate_scoped_token("read")})
    link = reader.post("/api/simulator/link").json()
    assert link["role"] == "viewer" and ".viewer." in link["url"]


def test_unreachable_simulator_reveals_no_details():
    from sim_bridge_client import SimBridgeClient

    status, body = SimBridgeClient("http://127.0.0.1:9", token=TOKEN, timeout=0.3).get_state()
    assert status == 503 and body["msg"] == "Simulator unreachable"
