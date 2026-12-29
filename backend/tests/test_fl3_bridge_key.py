# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""FL-3: a problem with the key of the simulator switches off the simulator, never the backend, and never the protection."""
import inspect
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

contracts = pytest.importorskip("sim_bridge_contracts")
import main  # noqa: E402
import sim_bridge_client  # noqa: E402
from security_config import get_or_create_api_token  # noqa: E402
from sim_bridge_client import KEY_MISSING, KeyUnavailable, SimBridgeClient  # noqa: E402

KEY = "k" * 43


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.delenv(contracts.BRIDGE_TOKEN_ENV, raising=False)
    return tmp_path / "UrbanFlow"


@pytest.fixture
def no_key(monkeypatch):
    """A client whose key cannot be read. state["error"] = None repairs it."""
    state = {"error": RuntimeError("Failed to provision"), "calls": 0}

    def read():
        state["calls"] += 1
        if state["error"]:
            raise state["error"]
        return KEY

    monkeypatch.setattr(sim_bridge_client, "get_or_create_bridge_token", read)
    monkeypatch.setattr(SimBridgeClient, "_exchange", lambda self, *a: (_ for _ in ()).throw(AssertionError("sent without a key")))
    state["client"] = SimBridgeClient()
    monkeypatch.setattr(main, "SIM_BRIDGE_CLIENT", state["client"])
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)
    return state


# --- The backend starts -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("problem", ["malformed setting", "folder is a file", "damaged key file"])
def test_the_backend_starts_and_only_the_simulator_is_off(problem, tmp_path):
    env = {k: v for k, v in os.environ.items() if k != contracts.BRIDGE_TOKEN_ENV}
    local = tmp_path / "local"
    local.mkdir()
    env.update(URBAN_FLOW_DATA_DIR=str(tmp_path / "data"), LOCALAPPDATA=str(local), HOME=str(local))
    base = local if sys.platform == "win32" else local / ".local" / "share"
    base.mkdir(parents=True, exist_ok=True)
    if problem == "malformed setting":
        env[contracts.BRIDGE_TOKEN_ENV] = "short"
    elif problem == "folder is a file":
        (base / "UrbanFlow").write_text("in the way")
    else:
        (base / "UrbanFlow").mkdir()
        (base / "UrbanFlow" / ".bridge_token").write_text("???")
    code = """
import sys; sys.path.insert(0, '.')
import main
from fastapi.testclient import TestClient
from security_config import get_or_create_api_token
api = TestClient(main.app, base_url='http://127.0.0.1:8000', headers={'Authorization': 'Bearer ' + get_or_create_api_token()})
print(api.get('/api/health').status_code, api.get('/api/v1/bridge/junctions').status_code, api.post('/api/simulator/link').status_code)
"""
    result = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT / "backend", env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-1500:]
    assert result.stdout.split()[-3:] == ["200", "503", "503"]
    assert "The simulator cannot be used" in result.stderr


def test_nothing_is_sent_without_a_key(no_key):
    api = TestClient(main.app, base_url="http://127.0.0.1:8000", headers={"Authorization": f"Bearer {get_or_create_api_token()}"})
    assert no_key["client"].call("state") == (503, {"ok": False, "connected": False, "msg": KEY_MISSING})
    assert no_key["client"].auth_headers() == {}
    with pytest.raises(KeyUnavailable):
        no_key["client"].page_url()
    answer = api.post("/api/simulator/link")
    assert answer.status_code == 503 and answer.json()["detail"] == KEY_MISSING
    assert api.get("/api/v1/corridor/dashboard-state").json()["bridge_health"]["last_error"] == KEY_MISSING
    assert api.post("/api/v1/corridor/control-mode", json={"mode": "fixed"}).status_code == 200
    main.GLOBAL_CORRIDOR_RUNTIME.set_control_mode("coordinated_emergency")


def test_it_is_tried_again_but_not_at_every_request(no_key, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(sim_bridge_client.time, "monotonic", lambda: clock[0])
    client = no_key["client"]
    client._key_retry_at = clock[0] + 5
    before = no_key["calls"]
    for _ in range(20):
        client.call("state")
    assert no_key["calls"] == before
    no_key["error"] = None
    assert not client._have_key()
    clock[0] += 6
    assert client._have_key() and client.auth_headers() == {"X-UrbanFlow-Bridge-Token": KEY}
    assert client.page_url().startswith("http://127.0.0.1:8765/#login=")


def test_the_launcher_starts_the_app_without_the_simulator(monkeypatch):
    sys.path.insert(0, str(ROOT))
    import launch_app

    shown, started = [], []
    monkeypatch.setenv("URBANFLOW_START_SIMULATOR", "1")
    monkeypatch.setattr(launch_app, "try_launch_electron", lambda: None)
    monkeypatch.setattr(launch_app, "missing_files_problem", lambda wanted: None)
    monkeypatch.setattr(launch_app, "_provision_bridge_token", lambda: (_ for _ in ()).throw(RuntimeError(r"C:\secret\path")))
    monkeypatch.setattr(launch_app, "show_error", shown.append)
    monkeypatch.setattr(launch_app, "start_simulator", lambda token: pytest.fail("without a key"))
    monkeypatch.setattr(launch_app, "start_backend", lambda token: started.append(token))
    monkeypatch.setattr(launch_app, "signed_in_url", lambda: "x")
    monkeypatch.setattr(launch_app, "launch_edge_app", lambda url: None)
    monkeypatch.setattr(launch_app, "launch_fallback_browser", lambda url: None)
    assert launch_app.main() == 0 and started == [None]
    assert len(shown) == 1 and "simulator" in shown[0] and "secret" not in shown[0]


# --- The file is protected --------------------------------------------------------------------------------------------------
def test_the_file_is_private_before_the_key_is_in_it(folder, monkeypatch):
    seen = []
    real = contracts._secure_bridge_path

    def look(path):
        seen.append((path.name, path.stat().st_size if path.is_file() else None))
        real(path)

    monkeypatch.setattr(contracts, "_secure_bridge_path", look)
    contracts.get_or_create_bridge_token(folder / ".bridge_token")
    assert seen[0] == ("UrbanFlow", None)
    assert seen[1][0].startswith(".bridge_") and seen[1][1] == 0, "the key was already in the file"


@pytest.mark.parametrize("failing", ["folder", "file"])
def test_a_key_that_cannot_be_protected_is_not_used(failing, folder, monkeypatch):
    def refuse(path):
        if path.is_dir() == (failing == "folder"):
            raise OSError("access denied")

    monkeypatch.setattr(contracts, "_secure_bridge_path", refuse)
    with pytest.raises(RuntimeError):
        contracts.get_or_create_bridge_token(folder / ".bridge_token")
    assert list(folder.iterdir()) == [], "something was left behind"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows rights")
def test_a_failure_of_icacls_is_noticed(folder, monkeypatch):
    with pytest.raises(OSError):
        contracts._secure_bridge_path(folder / "missing")
    monkeypatch.setattr(contracts, "_windows_user_sid", lambda: "S-1-5-99999-1")
    folder.mkdir()
    monkeypatch.setattr(contracts, "_windows_program", lambda name: str(Path(os.environ["SystemRoot"]) / "System32" / "where.exe"))
    with pytest.raises(OSError):
        contracts._secure_bridge_path(folder)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows rights")
def test_only_this_user_has_rights_whatever_the_environment_says(folder, monkeypatch):
    monkeypatch.setenv("USERNAME", "Everyone")
    contracts.get_or_create_bridge_token(folder / ".bridge_token")
    for path in (folder, folder / ".bridge_token"):
        text = subprocess.run(["icacls", str(path)], capture_output=True, text=True).stdout
        assert text.count(":(") == 1 and "Everyone" not in text, text


def test_a_file_whose_rights_cannot_be_set_is_replaced_with_the_same_key(folder, monkeypatch):
    path = folder / ".bridge_token"
    key = contracts.get_or_create_bridge_token(path)
    real = contracts._secure_bridge_path

    def foreign(p):  # for example a file that belongs to the administrator
        if p == path:
            raise OSError("access denied")
        real(p)

    monkeypatch.setattr(contracts, "_secure_bridge_path", foreign)
    assert contracts.get_or_create_bridge_token(path) == key == path.read_text()
    assert [p.name for p in folder.iterdir()] == [".bridge_token"]


def test_programs_that_start_together_get_the_same_key(folder):
    keys, gate = [], threading.Barrier(6)

    def start():
        gate.wait()
        keys.append(contracts.get_or_create_bridge_token(folder / ".bridge_token"))

    threads = [threading.Thread(target=start) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(keys) == 6 and len(set(keys)) == 1
    assert [p.name for p in folder.iterdir()] == [".bridge_token"]


def test_rotation_still_replaces_the_key_and_repairs_a_damaged_file(folder):
    path = folder / ".bridge_token"
    first = contracts.get_or_create_bridge_token(path)
    path.write_text("???")
    with pytest.raises(ValueError):
        contracts.get_or_create_bridge_token(path)
    second = contracts.rotate_bridge_token(path)
    assert second != first and contracts.get_or_create_bridge_token(path) == second


# --- One contract -----------------------------------------------------------------------------------------------------------
def test_the_backend_and_the_simulator_have_the_same_contracts():
    other = ROOT / "simulator" / "simulation" / "bridge_contracts.py"
    if not other.is_file():
        pytest.skip("simulator add-on is not here")
    ours = (ROOT / "backend" / "sim_bridge_contracts.py").read_text(encoding="utf-8")
    assert ours == other.read_text(encoding="utf-8"), "change both files together"
    assert "def assert_localhost_url" in ours and "class BoundedMessageQueue" in ours
    assert "assert_localhost_url" in inspect.getsource(SimBridgeClient.__init__)
