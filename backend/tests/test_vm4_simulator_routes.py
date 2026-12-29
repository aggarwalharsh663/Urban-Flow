# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
VM-4, the VIT branch's copy of FH-2: every endpoint that reaches the simulator, found in the code instead of listed by
hand. A new endpoint is therefore checked too. The bridge itself is tested in test_fh2_simulator_proxy.py.
"""
import ast
import inspect
import socket
import time

import pytest
from fastapi.testclient import TestClient

import main
from sim_bridge_client import OPERATIONS, SimBridgeClient
from tests.test_fh2_simulator_proxy import POSTS, SECRET_PATH, api, endless, fake  # noqa: F401  (fake is a fixture)

REACHES = {"_proxy_sim_request", "SIM_BRIDGE_CLIENT", "_simulator_junctions"}
TREE = ast.parse(inspect.getsource(main))


def names(node) -> set:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def simulator_routes() -> list:
    found = {node.name for node in ast.walk(TREE) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.decorator_list and names(node) & REACHES}
    return sorted((method, route.path) for route in main.app.routes if getattr(route, "endpoint", None)
                  and route.endpoint.__name__ in found for method in route.methods)


ROUTES = simulator_routes()


def send(client, method, path, **extra):
    if method == "POST":
        extra.setdefault("json", POSTS[path]() if path in POSTS else {})
    if path.endswith("/observations"):
        path += "?source=simulation"
    return client.request(method, path, **extra)


def test_the_search_finds_the_known_routes():
    assert {path for method, path in ROUTES if method == "POST"} >= set(POSTS)
    assert {("GET", "/api/simulator/state"), ("POST", "/api/simulator/link"), ("GET", "/api/v1/corridor/dashboard-state"),
            ("GET", "/api/v1/traffic-input/observations")} <= set(ROUTES)


@pytest.mark.parametrize("method, path", ROUTES)
def test_no_way_in_without_a_valid_sign_in(fake, method, path):  # noqa: F811
    own = "http://127.0.0.1:8000"
    for headers in ({}, {"Origin": own}, {"Origin": main.TRAFFIC_SIM_BASE, "Referer": own + "/"}, {"X-API-Token": "w" * 43}, {"X-API-Token": ""},
                    {"Authorization": "Bearer " + "w" * 43}, {"Cookie": f"{main.SESSION_COOKIE}=invented", "X-UF-Session": "invented", "Origin": own},
                    {"X-UrbanFlow-Bridge-Token": "k" * 43, "X-Forwarded-For": "127.0.0.1"}):
        answer = send(TestClient(main.app, base_url=own), method, path, headers=headers)
        # A POST from another site is refused even before the sign-in is looked at (UF-10)
        other_site = method == "POST" and headers.get("Origin") == main.TRAFFIC_SIM_BASE
        assert answer.status_code == (403 if other_site else 401), headers
    assert fake.seen == []


@pytest.mark.parametrize("trouble", ["offline", "timeout", "too large", "not JSON", "internal error"])
def test_a_broken_simulator_gives_a_short_safe_answer_in_time(fake, monkeypatch, trouble):  # noqa: F811
    if trouble == "offline":
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        monkeypatch.setattr(main, "SIM_BRIDGE_CLIENT", SimBridgeClient(f"http://127.0.0.1:{port}", timeout=0.4, token="k" * 43))
    fake.answer = {"offline": None, "timeout": lambda h: time.sleep(3), "too large": endless,
                   "not JSON": lambda h: h.send(b"<html>" + SECRET_PATH.encode(), kind="text/html"),
                   "internal error": lambda h: h.send(b'{"msg": "Traceback in C:\\\\Users\\\\someone\\\\secret.txt"}', 500)}[trouble]
    client = api()
    for method, path in ROUTES:
        started = time.monotonic()
        answer = send(client, method, path)
        assert time.monotonic() - started < 4, path
        # Some pages stay useful without the simulator and say that it is not connected; nothing may end in a crash.
        assert answer.status_code in (200, 502, 503), (path, answer.text)
        assert answer.headers["content-type"].startswith("application/json")
        for internal in ("Traceback", "secret", "WinError", "Errno", "Connection", str(main.TRAFFIC_SIM_BASE) + "/api"):
            assert internal not in answer.text, (path, internal)


def test_the_target_never_comes_from_a_request():
    """Only fixed operation names are passed on, and main.py has no other way to open a connection."""
    calls = [n for n in ast.walk(TREE) if isinstance(n, ast.Call) and "_proxy_sim_request" == getattr(n.func, "id", None)]
    assert len(calls) >= 10
    for call in calls:
        assert isinstance(call.args[1], ast.Constant) and call.args[1].value in OPERATIONS, ast.unparse(call)
    direct = [n for n in ast.walk(TREE) if isinstance(n, ast.Call) and ast.unparse(n.func) == "SIM_BRIDGE_CLIENT.call"]
    assert all(isinstance(n.args[0], ast.Constant) and n.args[0].value in OPERATIONS for n in direct)
    imported = {a.name.split(".")[0] if isinstance(n, ast.Import) else n.module for n in ast.walk(TREE)
                if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert not imported & {"httpx", "requests", "aiohttp", "http.client", "urllib.request", "socket"}
    assert "urlopen" not in inspect.getsource(main)
