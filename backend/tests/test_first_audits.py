# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Points of the audits 414e1fa (UF-21 to UF-25) and 5228d4d (VL-2, VL-3, VL-6) that no other test covers."""
import hashlib
import json
import math
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import ipc_worker
import main
import security_config
from services import detection, planning
from services.vit_controller import control_network

ROOT = Path(__file__).resolve().parents[2]
COUNTS = {"North": 1, "South": 2, "East": 3, "West": 4}
HEADERS = {"X-API-Token": security_config.get_or_create_api_token()}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(ipc_worker, "REPORT_DIR", tmp_path)
    return TestClient(main.app)


def new_report(client):
    return client.post("/api/simulate", json={"counts": COUNTS}, headers=HEADERS).json()["report_id"]


# --- UF-22 ---
@pytest.mark.parametrize("budget", [None, math.inf, -math.inf, math.nan, True, "120", [120]])
def test_planner_refuses_impossible_times(budget):
    with pytest.raises(ValueError):
        planning.create_signal_plan(COUNTS, green_budget=budget)
    with pytest.raises(ValueError):
        planning.calculate_green_times(COUNTS, green_budget=budget)
    with pytest.raises(ValueError):
        ipc_worker.handle_simulate({"counts": COUNTS, "green_budget": budget})


@pytest.mark.parametrize("content", ["", "{", "[]", "null", "{}", '{"counts": {"North": 1}}', "\x00\x01",
                                     '{"counts": {"North": "x", "South": 1, "East": 1, "West": 1}, "junction_name": "a", "source": "b", "analysed_at": "c"}'])
def test_damaged_report_gives_a_clear_answer(client, tmp_path, content):
    report = new_report(client)
    (tmp_path / f"{report}.json").write_text(content)
    answers = [client.get(f"/api/reports/{report}", headers=HEADERS),
               client.put(f"/api/reports/{report}/cycle", json={"green_budget": 100}, headers=HEADERS),
               client.put(f"/api/reports/{report}/counts", json={"counts": COUNTS}, headers=HEADERS)]
    assert [a.status_code for a in answers] == [409] * 3 and all("damaged" in a.json()["detail"] for a in answers)
    with pytest.raises(ValueError, match="damaged"):
        ipc_worker.handle_get_report({"report_id": report})


def test_changes_of_one_report_do_not_overlap(client, monkeypatch):
    report, inside, most = new_report(client), [], []
    real = main.create_signal_plan

    def slow(*args, **kwargs):
        inside.append(1)
        most.append(len(inside))
        time.sleep(0.05)
        inside.pop()
        return real(*args, **kwargs)

    monkeypatch.setattr(main, "create_signal_plan", slow)
    codes = []
    threads = [threading.Thread(target=lambda n=n: codes.append(client.put(
        f"/api/reports/{report}/cycle", json={"green_budget": 100 + n}, headers=HEADERS).status_code)) for n in range(5)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert codes == [200] * 5 and max(most) == 1


# --- UF-23 ---
def test_very_large_model_is_not_opened(tmp_path, monkeypatch):
    model = tmp_path / "big.pt"
    model.write_bytes(b"x" * 2000)
    monkeypatch.setenv("CUSTOM_TRUSTED_MODEL_SHA256", hashlib.sha256(model.read_bytes()).hexdigest())
    assert security_config.verify_model_integrity(model)
    monkeypatch.setattr(security_config, "MAX_MODEL_BYTES", 1000)
    assert not security_config.verify_model_integrity(model)


def test_permission_for_unknown_models_ends_with_the_setting(tmp_path, monkeypatch):
    model = tmp_path / "own.pt"
    model.write_bytes(b"x")
    monkeypatch.delenv("CUSTOM_TRUSTED_MODEL_SHA256", raising=False)
    monkeypatch.setenv("ALLOW_CUSTOM_UNPINNED_MODELS", "true")
    assert security_config.verify_model_integrity(model)
    monkeypatch.delenv("ALLOW_CUSTOM_UNPINNED_MODELS")
    assert not security_config.verify_model_integrity(model)


def test_refused_model_is_reported_as_not_available(tmp_path, monkeypatch):
    model = tmp_path / "own.pt"
    model.write_bytes(b"x")
    for name in ("CUSTOM_TRUSTED_MODEL_SHA256", "ALLOW_CUSTOM_UNPINNED_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("YOLO_MODEL_PATH", str(model))
    monkeypatch.setattr(detection, "_model", None)
    monkeypatch.setattr(detection, "_refused", None)
    assert detection.get_detection_status()["model_available"]
    with pytest.raises(detection.ModelUnavailableError):
        detection._get_model()
    assert not detection.get_detection_status()["model_available"]
    model.write_bytes(b"new file")
    assert detection.get_detection_status()["model_available"]  # another file gets another chance


def test_setup_checks_the_packages_for_pictures_too():
    script = (ROOT / "backend/setup.ps1").read_text(encoding="utf-8")
    assert all(f"'{name}'" in script for name in ("fastapi", "cv2", "torch", "ultralytics"))
    assert script.count("-c $CheckPackages") == 2


# --- UF-24 ---
def test_two_videos_for_one_direction_are_refused(tmp_path):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\0" * 100)
    with pytest.raises(Exception) as error:
        ipc_worker._analyse_multi_video({"videos": {"North": str(clip), "north": str(clip)}}, None, lambda: False)
    assert isinstance(error.value, (ValueError, security_config.InvalidMediaError))


@pytest.mark.parametrize("fps", [None, math.nan, math.inf, True, "2"])
def test_sample_rate_must_be_a_number(fps):
    with pytest.raises(ValueError):
        ipc_worker.whole_or_part(fps)


def test_report_of_a_stopped_analysis_is_removed(client, tmp_path, monkeypatch):
    def analysis(data, req_id=None):
        report = ipc_worker.handle_simulate({"counts": COUNTS})
        assert (tmp_path / f"{report['report_id']}.json").is_file()
        ipc_worker.cancel_request(req_id)
        return report

    monkeypatch.setitem(ipc_worker.HANDLERS, "analyse-image", analysis)
    monkeypatch.setenv("URBAN_FLOW_IPC_TOKEN", "t" * 40)
    answer = ipc_worker.process_ipc_request({"id": "stop1", "action": "analyse-image", "token": HEADERS["X-API-Token"], "scope": "admin", "data": {}})
    assert answer["result"] == {"cancelled": True} and list(tmp_path.glob("*.json")) == []


# --- UF-25 ---
def test_refused_requests_have_the_security_headers(client):
    normal = client.get("/api/health")
    for answer, code in ((client.get("/api/health", headers={"Host": "evil.example"}), 400),
                         (client.get("/api/health", headers={"Host": ""}), 400),
                         (client.post("/api/simulate", headers={"Origin": "https://evil.example"}), 403)):
        assert answer.status_code == code
        for name in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy", "Cache-Control"):
            assert answer.headers[name] == normal.headers[name]


def test_only_real_addresses_are_allowed_origins(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "null, *, file://, javascript:x, evil, https://a.example/path, https://ok.example, app://urbanflow")
    assert security_config.get_allowed_origins() == ["https://ok.example", "app://urbanflow"]
    monkeypatch.delenv("ALLOWED_ORIGINS")
    assert not [o for o in security_config.get_allowed_origins() if ":3000" in o]


def test_env_file_is_read_before_the_settings():
    source = (ROOT / "backend/security_config.py").read_text(encoding="utf-8")
    assert source.index("load_dotenv(Path") < source.index("os.getenv(")
    assert '"testserver"' not in source


# --- VL-2, VL-3, VL-6 ---
@pytest.mark.parametrize("wait,red,elapsed", [(0, 0, 0), (100000, 1000000, 1000000), (100000, None, 0)])
def test_controller_at_the_limits(client, wait, red, elapsed):
    road = {"vehicles": 500, "stopped": 500, "wait_seconds": wait, "emergency": False, "red_seconds": red}
    junction = {"id": "J1", "name": "<img src=x onerror=alert(1)>", "current": 0, "elapsed": elapsed,
                "approaches": [{**road, "from_deg": d} for d in (0, 90, 180, 270)]}
    answer = control_network([junction])[0]
    assert answer["approach"] in range(4) and 5 <= answer["green_seconds"] <= 120
    assert "<img" not in json.dumps(answer)


def test_simulation_panel_shows_only_fixed_text_and_numbers():
    bridge = (ROOT / "vit_sim/urbanflow_bridge.js").read_text(encoding="utf-8")
    assert len(re.findall(r"innerHTML\s*=", bridge)) == 2 and "insertAdjacentHTML" not in bridge
    banner = bridge.split("function drawBanner()")[1].split("innerHTML")[0]
    assert set(re.findall(r"\$\{(.*?)\}", banner)) == {"n", "junctions.length"}


def test_map_and_its_ready_made_mask_belong_together():
    page = (ROOT / "vit_sim/index.html").read_text(encoding="utf-8")
    data = next(line for line in page.splitlines() if line.startswith("const D="))
    mask = (ROOT / "vit_sim/campus_mask.bin").read_bytes()
    assert (hashlib.sha1(data.encode()).hexdigest(), hashlib.sha1(mask).hexdigest(), re.search(r"MASK_MAP=(\d+)", page).group(1)) == (
        "7ff9aa37e89c412ac2cae35b5efc83fc70642c1e", "851b33207aafaeadf7f1d240cc65b6f14d953d75", "2965107172"), "Renew campus_mask.bin and MASK_MAP after a change of the map"
