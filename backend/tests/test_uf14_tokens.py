# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-14: tokens that end, can be revoked, cannot be guessed and are accepted in one place only."""
import io
import json
import logging
import os
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

import ipc_worker
import main
import security_config as sc
import session_auth
from services.error_log import redact

COUNTS = {"counts": dict.fromkeys(main.DIRECTIONS, 5)}


@pytest.fixture(autouse=True)
def own_token_file(tmp_path, monkeypatch):
    monkeypatch.delenv("URBAN_FLOW_API_TOKEN", raising=False)
    monkeypatch.setattr(sc, "TOKEN_FILE", tmp_path / ".urban_flow_token")
    monkeypatch.setattr(sc, "_api_token_cache", None)
    monkeypatch.setattr(sc, "_api_token_source", None)
    monkeypatch.setattr(main, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)


@pytest.fixture
def call():
    client = TestClient(main.app)

    def send(token, write=False, header="X-API-Token"):
        headers = {} if token is None else {header: token}
        return (client.post("/api/simulate", json=COUNTS, headers=headers) if write else client.get("/api/directions", headers=headers)).status_code
    return send


@pytest.fixture
def clock(monkeypatch):
    real, shift = time.time, [0.0]
    monkeypatch.setattr(sc.time, "time", lambda: real() + shift[0])
    return shift


def test_valid_and_missing_token(call):
    assert call(sc.generate_scoped_token("read")) == 200
    assert call("Bearer " + sc.generate_scoped_token("read"), header="Authorization") == 200
    assert call(sc.get_or_create_api_token(), write=True) == 200
    assert call(None) == 401 and call("") == 401


def test_every_token_is_different():
    tokens = {sc.generate_scoped_token("read") for _ in range(50)}
    assert len(tokens) == 50 and len({t.split(".")[3] for t in tokens}) == 50


def test_expired_token(call, clock):
    token = sc.generate_scoped_token("read", 3600)
    clock[0] = 3590
    assert call(token) == 200
    clock[0] = 3601
    assert call(token) == 401 and not sc.verify_api_token(token) and not sc.verify_token_scope(token, "read")


@pytest.mark.parametrize("seconds", [0, -5, 59, 91 * 24 * 3600, float("inf")])
def test_a_token_without_a_sensible_end_is_not_made(seconds):
    with pytest.raises(ValueError):
        sc.generate_scoped_token("read", seconds)


def test_changed_tokens(call):
    prefix, scope, expiry, nonce, signature = sc.generate_scoped_token("read").split(".")
    for parts in (
        (prefix, "admin", expiry, nonce, signature),
        (prefix, "reports:write", expiry, nonce, signature),
        (prefix, scope, str(int(expiry) + 1), nonce, signature),
        (prefix, scope, expiry, nonce + "a", signature),
        (prefix, scope, expiry, nonce, signature[:-1] + ("0" if signature[-1] != "0" else "1")),
        (prefix, scope, expiry, nonce, signature[:32]),
        (prefix, scope, expiry, nonce, ""),
        ("uflc1", scope, expiry, nonce, signature),
    ):
        assert call(".".join(parts)) == 401, parts


@pytest.mark.parametrize("token", ["x", "ufs2", "ufs2....", "ufs2.read.9999999999999.a.b", "ufs2.read.\u0661.a.b", "ufs2.read.1e9.a.b", "." * 5000, "null", "a" * 100_000])
def test_malformed_tokens(call, token):
    assert sc.get_token_scopes(token) == set()
    if token.isascii():
        assert call(token) == 401


def test_the_endless_tokens_of_earlier_versions_are_refused(call):
    import hashlib
    import hmac
    for scope in sc.ALL_SCOPES:
        signature = hmac.new(sc.get_or_create_api_token().encode(), f"scope:{scope}".encode(), hashlib.sha256).hexdigest()
        assert call(f"uf_{scope[:4]}_{signature[:32]}") == 401


def test_scopes_are_enforced(call):
    assert call(sc.generate_scoped_token("read"), write=True) == 403
    assert call(sc.generate_scoped_token("inference:write"), write=True) == 403
    writer = sc.generate_scoped_token("reports:write")
    assert call(writer, write=True) == 200 and call(writer) == 200
    assert sc.get_token_scopes(writer) == {"read", "reports:write"}


def test_one_token_can_be_revoked(call):
    first, second = sc.generate_scoped_token("read"), sc.generate_scoped_token("read")
    assert sc.revoke_scoped_token(first + "\n") and sc.revoke_scoped_token(first)
    assert call(first) == 401 and call(second) == 200
    stored = sc._retired_file().read_text()
    assert first not in stored and len(stored.split()) == 1
    assert not sc.revoke_scoped_token("ufs2.read.1.a.b") and not sc.revoke_scoped_token(sc.get_or_create_api_token())


def test_access_is_denied_if_the_list_of_revoked_tokens_cannot_be_read(call):
    token = sc.generate_scoped_token("read")
    sc._retired_file().mkdir()
    assert call(token) == 401


def test_a_new_master_token_ends_all_others(call):
    master, scoped = sc.get_or_create_api_token(), sc.generate_scoped_token("read")
    sc.rotate_api_token()
    assert call(master) == 401 and call(scoped) == 401
    assert call(sc.generate_scoped_token("read")) == 200


@pytest.mark.parametrize("weak", ["a", "1234", "password", "0" * 64, "abcabcabcabcabcabcabcabcabcabcabcabc"])
def test_a_token_that_is_easy_to_guess_is_ignored(call, monkeypatch, caplog, weak):
    monkeypatch.setenv("URBAN_FLOW_API_TOKEN", weak)
    with caplog.at_level(logging.ERROR):
        assert call(weak) == 401
    assert "easy to guess" in caplog.text and (weak not in caplog.text.split("easy to guess")[0] or len(weak) < 9)
    assert len(sc.get_or_create_api_token()) >= 43


def test_a_strong_token_of_the_owner_still_works(call, monkeypatch):
    monkeypatch.setenv("URBAN_FLOW_API_TOKEN", "my-own-token-7f3a9c1e5b2d8f4a6c0e")
    assert call("my-own-token-7f3a9c1e5b2d8f4a6c0e", write=True) == 200


def test_a_busy_token_file_does_not_replace_the_token(monkeypatch):
    master, read, busy = sc.get_or_create_api_token(), type(sc.TOKEN_FILE).read_text, [3]

    def sometimes(self, *args, **kwargs):
        if self == sc.TOKEN_FILE and busy[0]:
            busy[0] -= 1
            raise PermissionError(13, "used by another program")
        return read(self, *args, **kwargs)
    monkeypatch.setattr(type(sc.TOKEN_FILE), "read_text", sometimes)
    monkeypatch.setattr(sc, "_api_token_cache", None)
    assert sc.get_or_create_api_token() == master and busy == [0]


def test_other_places_for_a_token_are_refused():
    token = sc.get_or_create_api_token()
    client = TestClient(main.app)
    assert client.get("/api/directions", params={"token": token, "x-api-token": token}).status_code == 401
    for name in ("urban_flow_token", "X-API-Token", session_auth.SESSION_COOKIE):
        assert TestClient(main.app, cookies={name: sc.generate_scoped_token("admin")}).get("/api/directions").status_code == 401


def ipc(token=None, action="directions", **request):
    return ipc_worker.process_ipc_request({"id": "x", "action": action, "data": {}, **({"token": token} if token else {}), **request})["ok"]


def test_the_desktop_worker(monkeypatch, clock):
    session = "0f1e2d3c4b5a69788796a5b4c3d2e1f0" * 2
    monkeypatch.setenv("URBAN_FLOW_IPC_TOKEN", session)
    assert ipc(session) and not ipc() and not ipc("wrong")
    assert not ipc(data={"token": session}), "the page fills this part"
    reader = sc.generate_scoped_token("read", 3600)
    assert ipc(reader) and not ipc(reader, action="simulate", data=COUNTS)
    clock[0] = 3601
    assert not ipc(reader)
    monkeypatch.setenv("URBAN_FLOW_IPC_TOKEN", "1234")
    assert not ipc("1234")


def test_tokens_do_not_reach_the_log():
    for token in (sc.generate_scoped_token("read"), session_auth.create_launch_code(), sc.get_or_create_api_token()):
        assert token not in redact(f"request failed for {token} at 12:00") and token[-20:] not in redact(f"x {token}")


def test_commands(capsys, monkeypatch, call):
    assert session_auth._main(["create-token", "--scope", "read", "--hours", "2"]) == 0
    token = capsys.readouterr().out.strip()
    assert call(token) == 200 and abs(int(token.split(".")[2]) - time.time() - 7200) < 10
    monkeypatch.setattr(sys, "stdin", io.StringIO(token + "\n"))
    assert session_auth._main(["revoke-token"]) == 0 and token not in capsys.readouterr().out
    assert call(token) == 401
    monkeypatch.setattr(sys, "stdin", io.StringIO("nonsense\n"))
    assert session_auth._main(["revoke-token"]) == 1
    with pytest.raises(SystemExit):
        session_auth._main(["create-token", "--scope", "read", "--hours", "99999"])


def test_the_simulator_key_can_be_replaced(tmp_path):
    pytest.importorskip("sim_bridge_contracts")
    env = {**os.environ, "LOCALAPPDATA": str(tmp_path), "HOME": str(tmp_path), "URBAN_FLOW_DATA_DIR": str(tmp_path)}
    env.pop("URBANFLOW_BRIDGE_TOKEN", None)
    read = "import json, sim_bridge_contracts as s; print(json.dumps([str(s.default_bridge_token_path()), s.get_or_create_bridge_token()]))"

    def run(*args):
        return subprocess.run([sys.executable, "-B", *args], cwd=ipc_worker.BASE_DIR, env=env, capture_output=True, text=True, timeout=60)
    path, before = json.loads(run("-c", read).stdout)
    assert path.startswith(str(tmp_path))
    done = run("session_auth.py", "rotate-simulator-key")
    after = json.loads(run("-c", read).stdout)[1]
    assert done.returncode == 0 and before != after and after not in done.stdout + done.stderr
