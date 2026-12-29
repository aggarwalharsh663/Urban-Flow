# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-09: a made-up X-Forwarded-For header gives nobody a new rate limit, and wrong tokens are limited too."""
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import main
import security_config
from security_config import client_identity, get_or_create_api_token

LIMIT, WINDOW = security_config.RATE_LIMIT_DEFAULTS["simulate"]
FAILURES, _ = security_config.RATE_LIMIT_DEFAULTS["auth_failure"]
PLAN = {"counts": {"North": 5, "South": 4, "East": 3, "West": 2}}
PATH = "/api/calculate-signal-plan"


def client(address="198.51.100.7") -> TestClient:
    return TestClient(main.app, base_url="http://127.0.0.1:8000", client=(address, 40000))


def good(**headers):
    return {"X-API-Token": get_or_create_api_token(), **headers}


def plans(c, count, headers=lambda i: {}):
    return Counter(c.post(PATH, json=PLAN, headers=good(**headers(i))).status_code for i in range(count))


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    monkeypatch.delenv("URBANFLOW_TRUSTED_PROXIES", raising=False)


# ---- the address ------------------------------------------------------------------------------------------------------
def test_one_client_has_one_limit():
    assert plans(client(), 35) == {200: LIMIT, 429: 35 - LIMIT}


@pytest.mark.parametrize("header", [
    lambda i: f"203.0.113.{i}", lambda i: f"127.0.0.1, 10.0.0.{i}", lambda i: f"10.0.0.{i}:{1000 + i}", lambda i: f"2001:db8:{i}::1",
    lambda i: f"nonsense-{i}", lambda i: "," * i,
])
def test_changing_or_forged_headers_give_no_new_limit(header):
    assert plans(client(), 35, lambda i: {"X-Forwarded-For": header(i)}) == {200: LIMIT, 429: 35 - LIMIT}


def test_other_address_headers_are_ignored_too():
    assert plans(client(), 35, lambda i: {"X-Real-IP": f"10.0.0.{i}", "Forwarded": f"for=10.0.0.{i}"})[429] == 35 - LIMIT


def test_different_clients_do_not_disturb_each_other():
    assert plans(client("198.51.100.1"), 35)[429] == 35 - LIMIT
    assert plans(client("198.51.100.2"), LIMIT) == {200: LIMIT}


def test_a_trusted_proxy_tells_the_clients_apart(monkeypatch):
    monkeypatch.setenv("URBANFLOW_TRUSTED_PROXIES", "10.0.0.5, 10.9.0.0/24")
    proxy = client("10.0.0.5")
    # The client writes a new address each time, the proxy adds the real one at the end
    assert plans(proxy, 35, lambda i: {"X-Forwarded-For": f"203.0.113.{i}, 198.51.100.1"}) == {200: LIMIT, 429: 35 - LIMIT}
    assert plans(proxy, LIMIT, lambda i: {"X-Forwarded-For": "198.51.100.2"}) == {200: LIMIT}
    # A second proxy of ours in between
    assert plans(proxy, 1, lambda i: {"X-Forwarded-For": "203.0.113.9, 198.51.100.1, 10.9.0.3"}) == {429: 1}


def test_an_untrusted_proxy_is_an_ordinary_client(monkeypatch):
    monkeypatch.setenv("URBANFLOW_TRUSTED_PROXIES", "10.0.0.5")
    assert plans(client("10.0.0.6"), 35, lambda i: {"X-Forwarded-For": f"203.0.113.{i}"}) == {200: LIMIT, 429: 35 - LIMIT}


@pytest.mark.parametrize("peer, header, trusted, expected", [
    ("10.0.0.5", ["198.51.100.1"], "", "10.0.0.5"),
    ("10.0.0.5", ["198.51.100.1"], "10.0.0.5", "198.51.100.1"),
    ("10.0.0.5", ["1.1.1.1", "198.51.100.1:5555"], "10.0.0.5", "198.51.100.1"),  # header sent twice
    ("10.0.0.5", ["1.1.1.1, garbage"], "10.0.0.5", "10.0.0.5"),
    ("10.0.0.5", ["198.51.100.1"], "*", "10.0.0.5"), ("10.0.0.5", ["198.51.100.1"], "0.0.0.0/0", "10.0.0.5"),
    ("10.0.0.5", ["198.51.100.1"], "10.0.0.5,typo", "10.0.0.5"),
    ("::ffff:10.0.0.5", ["198.51.100.1"], "10.0.0.5", "198.51.100.1"),
    ("fd00::1", ["2001:db8:1:2:3::4"], "fd00::/64", "2001:db8:1:2::/64"), ("::1", [], "", "::1"),
    ("2001:db8:1:2:aaaa::1", [], "", "2001:db8:1:2::/64"), (None, [], "", "unknown"),
    # uvicorn has already believed the header: the real address is lost, one shared limit for all of them
    ("203.0.113.9", ["203.0.113.9"], "", "forwarded-unverified"), ("203.0.113.9", ["203.0.113.9:77"], "", "forwarded-unverified"),
    ("10.0.0.5", ["9.9.9.9, 10.0.0.5"], "10.0.0.5", "forwarded-unverified"), ("nonsense", ["nonsense"], "", "forwarded-unverified"),
])
def test_identity(monkeypatch, peer, header, trusted, expected):
    monkeypatch.setenv("URBANFLOW_TRUSTED_PROXIES", trusted)
    assert client_identity(peer, header) == expected


def test_the_limit_ends_after_the_window(monkeypatch):
    c, now = client(), time.time()
    assert plans(c, 35)[429] == 35 - LIMIT
    monkeypatch.setattr(security_config.time, "time", lambda: now + WINDOW + 30)
    assert plans(c, 1) == {200: 1}


# ---- wrong credentials ---------------------------------------------------------------------------------------------------
REPORT = "/api/reports/" + "a" * 32


@pytest.mark.parametrize("path, headers", [
    (REPORT, lambda i: {"X-API-Token": f"wrong-{i}"}), (REPORT, lambda i: {"Authorization": f"Bearer wrong-{i}"}), (REPORT, lambda i: {}),
    (REPORT, lambda i: {"X-API-Token": "wrong", "X-Forwarded-For": f"203.0.113.{i}"}), ("/uploads/none.jpg?ticket=wrong", lambda i: {}),
])
def test_wrong_credentials_are_limited_and_valid_ones_still_work(path, headers):
    c = client()
    answers = [c.get(path, headers=headers(i)) for i in range(40)]
    assert [a.status_code for a in answers] == [401] * FAILURES + [429] * (40 - FAILURES)
    assert int(answers[-1].headers["retry-after"]) > 0
    assert c.get(REPORT, headers=good()).status_code == 404  # signed in, there is just no such report
    assert client("198.51.100.8").get(REPORT).status_code == 401


def test_wrong_tokens_on_different_endpoints_share_the_limit():
    c = client()
    codes = [c.post(p, json=PLAN, headers={"X-API-Token": "x"}).status_code for _ in range(20) for p in (PATH, "/api/simulate")]
    assert Counter(codes) == {401: FAILURES, 429: 40 - FAILURES}


# ---- the real start files --------------------------------------------------------------------------------------------------
STARTER = """
import os, runpy, sys, webbrowser
import uvicorn
script, port, trust = sys.argv[1], int(sys.argv[2]), sys.argv[3]
webbrowser.open = lambda *a, **k: True
def changed(real):
    def call(app, **options):
        options.update(port=port, log_level="critical")
        if trust == "yes":
            options["proxy_headers"] = True
        return real(app, **options)
    return call
uvicorn.run, uvicorn.Config = changed(uvicorn.run), changed(uvicorn.Config)  # run_vit_demo.py, run_web.py
sys.argv = [script, "--no-browser"]
sys.path.insert(0, os.path.dirname(script))
import run_vit_demo
run_vit_demo.demo_is_running = run_vit_demo.port_in_use = lambda: False
sys.exit(run_vit_demo.main()) if script.endswith("run_vit_demo.py") else runpy.run_path(script, run_name="__main__")
"""


@pytest.mark.parametrize("script, uvicorn_trusts", [("run_web.py", "no"), ("run_vit_demo.py", "no"), ("run_web.py", "yes")])
def test_the_reported_attack_on_a_running_server(script, uvicorn_trusts, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    token = "test-only-" + "0123456789abcdef" * 2
    env = {**os.environ, "URBAN_FLOW_DATA_DIR": str(tmp_path), "URBAN_FLOW_API_TOKEN": token}
    env.pop("FORWARDED_ALLOW_IPS", None)
    server = subprocess.Popen([sys.executable, "-B", "-c", STARTER, str(ROOT / script), str(port), uvicorn_trusts], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def call(path, headers, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, headers={"Host": "127.0.0.1:8000", **headers})
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.status
        except urllib.error.HTTPError as error:
            return error.code
    try:
        for _ in range(180):
            assert server.poll() is None, "the server stopped"
            try:
                if call("/api/session", {}) == 200:
                    break
            except OSError:
                time.sleep(0.5)
        json_body = json.dumps(PLAN).encode()
        codes = Counter(call(PATH, {"X-API-Token": token, "Content-Type": "application/json", "X-Forwarded-For": f"203.0.113.{i}"}, json_body) for i in range(35))
        assert codes == {200: LIMIT, 429: 35 - LIMIT}
        codes = Counter(call(REPORT, {"X-API-Token": "wrong", "X-Forwarded-For": f"203.0.113.{i}"}) for i in range(40))
        assert codes == {401: FAILURES, 429: 40 - FAILURES}
        assert call(REPORT, {"X-API-Token": token}) == 404
    finally:
        server.kill()
        server.wait()


def test_every_start_command_switches_the_trust_off():
    files = ["run_web.py", "run_vit_demo.py", "launch_app.py", "start.bat", "README.md", "backend/run-backend.bat",
             "backend/run-backend.ps1", "backend/run-backend-dev.ps1"]
    for name in files:
        if (ROOT / name).is_file():
            text = (ROOT / name).read_text(encoding="utf-8")
            assert "--no-proxy-headers" in text or "proxy_headers=False" in text, name
            for line in text.splitlines():
                if re.search(r"uvicorn main:app|uvicorn\.(run|Config)\(", line):
                    assert "--no-proxy-headers" in line or "proxy_headers=False" in line, f"{name}: {line}"
