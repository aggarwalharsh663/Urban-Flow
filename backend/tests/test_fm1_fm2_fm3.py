# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""FM-1 page policies, FM-2 session cookie, uploads and stored results, FM-3 the emergency simulation."""
import base64
import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import security_config
import session_auth
from services import video_tracker

ROOT = Path(__file__).resolve().parents[2]
TOKEN = {"X-API-Token": security_config.get_or_create_api_token()}
PICTURE = b"\xff\xd8\xff\xe0picture"


def client(**kwargs) -> TestClient:
    return TestClient(main.app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False, **kwargs)


def policy(path: str) -> dict:
    parts = [p.split() for p in client().get(path).headers["content-security-policy"].split(";") if p.strip()]
    assert len({p[0] for p in parts}) == len(parts)
    return {p[0]: p[1:] for p in parts}


# ---- FM-1: page policies ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["/", "/api/health", "/vit-sim/index.html"])
def test_every_page_has_the_strict_rules(path):
    rules = policy(path)
    assert rules["default-src"] == ["'self'"]
    for name in ("object-src", "base-uri", "form-action"):
        assert rules[name] == ["'none'"]
    assert rules["frame-ancestors"] == (["'self'"] if "vit-sim" in path else ["'none'"])
    everything = " ".join(" ".join(v) for v in rules.values())
    assert "*" not in everything and "unsafe-eval" not in everything and "http:" not in everything.split() and "https:" not in everything.split()
    assert "'unsafe-inline'" not in rules["script-src"]


def test_the_app_page_loads_nothing_from_the_internet():
    rules = policy("/")
    outside = {name: [v for v in values if "://" in v] for name, values in rules.items()}
    assert {k: v for k, v in outside.items() if v} == {"frame-src": ["http://127.0.0.1:8765"]}


def _allowed(rules: list[str], url: str) -> bool:
    """How a browser compares an address with a list: exact file, or a folder if the entry ends with a slash."""
    for rule in rules:
        if "://" not in rule:
            continue
        path = re.sub(r"^https://[^/]+", "", rule)
        if url == rule or (path.endswith("/") and url.startswith(rule)) or (not path and url.startswith(rule + "/")):
            return True
    return False


def test_the_simulation_may_load_what_it_uses_and_nothing_else():
    rules, page = policy("/vit-sim/index.html"), (ROOT / "vit_sim" / "index.html").read_text(encoding="utf-8")
    pictures = [re.sub(r"\$?\{\w+\}", "1", u) for u in re.findall(r"tileLayer\('(https://[^']+)'", page) + re.findall(r"img\.src=`(https://[^`]+)`", page)]
    assert len(pictures) == 6 and all(_allowed(rules["img-src"], url) for url in pictures)
    for url in ("https://www.google.com/collect", "https://unpkg.com/x.png", "https://mt1.google.com/other", "https://server.arcgisonline.com/x"):
        assert not _allowed(rules["img-src"], url), url
    assert rules["frame-src"] == ["'none'"]


def test_all_inline_scripts_of_both_pages_are_allowed():
    for path in ("/", "/vit-sim/index.html"):
        allowed = policy(path)["script-src"]
        scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", client().get(path).content.decode(), re.S)
        assert scripts
        for code in scripts:
            code = code.replace("\r\n", "\n")  # as the browser reads it
            digest = base64.b64encode(hashlib.sha256(code.replace("\0", "\ufffd").encode()).digest()).decode()
            assert f"'sha256-{digest}'" in allowed


def test_the_simulation_is_kept_apart_from_the_app():
    """Its own origin: it can neither read the session in the storage of the app nor press its buttons."""
    rights = policy("/vit-sim/index.html")["sandbox"]
    assert "allow-scripts" in rights
    assert not {"allow-same-origin", "allow-top-navigation", "allow-forms", "allow-modals"} & set(rights)
    frame = (ROOT / "frontend/src/components/urbanflow/VitLive.jsx").read_text(encoding="utf-8")
    assert re.search(r'FRAME_RIGHTS = "([^"]+)"', frame).group(1).split() == rights and "sandbox={FRAME_RIGHTS}" in frame


def test_the_kept_apart_page_gets_its_own_files_only():
    own = client().get("/vit-sim/campus_mask.bin", headers={"Origin": "null"})
    assert own.status_code == 200 and own.headers["access-control-allow-origin"] == "null"
    assert own.headers["cross-origin-resource-policy"] == "cross-origin" and "access-control-allow-credentials" not in own.headers
    foreign = client().get("/vit-sim/campus_mask.bin", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in foreign.headers
    for path in ("/", "/api/health", "/api/reports/x", "/uploads/x.jpg"):
        answer = client().get(path, headers={"Origin": "null", **TOKEN})
        assert "access-control-allow-origin" not in answer.headers, path
        assert answer.headers["cross-origin-resource-policy"] == "same-origin", path
    assert client().post("/api/simulate", json={}, headers={"Origin": "null", **TOKEN}).status_code == 403


def test_only_the_simulation_can_be_framed():
    assert client().get("/").headers["x-frame-options"] == "DENY"
    assert client().get("/vit-sim/index.html").headers["x-frame-options"] == "SAMEORIGIN"


@pytest.mark.skipif(not (ROOT / "simulator").is_dir(), reason="the corridor simulator is not part of this copy")
def test_the_corridor_page_needs_no_inline_script():
    game = (ROOT / "simulator/main/game.py").read_text(encoding="utf-8")
    rules = "".join(re.findall(r'"([^"]*)"', re.search(r"PAGE_POLICY = \((.*?)\n\)", game, re.S).group(1)))
    assert "script-src 'self';" in rules and "object-src 'none'; base-uri 'none'; form-action 'none'" in rules
    page = (ROOT / "simulator/web/index.html").read_text(encoding="utf-8")
    assert not re.search(r"\son\w+=", page) and not re.search(r"<script(?![^>]*\bsrc=\"/)", page) and "://" not in page.replace("http://www.w3.org", "")
    assert page.count("data-close") == 4 and "[data-close]" in (ROOT / "simulator/web/js/ui.js").read_text(encoding="utf-8")


# ---- FM-2: session cookie --------------------------------------------------------------------------------------
@pytest.fixture
def signed_in(tmp_path, monkeypatch):
    monkeypatch.setattr(session_auth.SESSIONS, "db_path", tmp_path / "sessions.sqlite3")
    monkeypatch.setattr(session_auth.SESSIONS, "_ready", False)
    page = TestClient(main.app, base_url="https://127.0.0.1", headers={"Host": "127.0.0.1:8000", "Origin": "http://127.0.0.1:8000"})
    page.answer = page.post("/api/session/login", json={"code": session_auth.create_launch_code()})
    page.headers["X-UF-Session"] = page.answer.json()["proof"]
    return page


def test_the_cookie_only_goes_to_the_api(signed_in):
    new, old = signed_in.answer.headers.get_list("set-cookie")
    parts = {p.strip().lower() for p in new.split(";")[1:]}
    assert {"path=/api", "httponly", "secure", "samesite=strict"} <= parts and not any(p.startswith("domain") for p in parts)
    assert 0 < int(next(p for p in parts if p.startswith("max-age")).partition("=")[2]) <= session_auth.SESSION_MAX_SECONDS
    assert old.startswith('uf_session=""') and "Path=/;" in old and "Max-Age=0" in old  # a cookie of an earlier version
    for path in ("/", "/uploads/a.jpg", "/assets/x.js", "/vit-sim/index.html", "/apis"):
        assert "cookie" not in signed_in.build_request("GET", path).headers, path
    assert "uf_session=" in signed_in.build_request("GET", "/api/session").headers["cookie"]


def test_an_old_cookie_does_not_disturb_a_new_sign_in(signed_in):
    signed_in.cookies.set("uf_session", "o" * 43, domain="127.0.0.1", path="/")
    answer = signed_in.post("/api/session/login", json={"code": session_auth.create_launch_code()})
    signed_in.headers["X-UF-Session"] = answer.json()["proof"]
    assert [c.path for c in signed_in.cookies.jar] == ["/api"]
    assert signed_in.get("/api/session").json()["authenticated"] is True


def test_signing_out_removes_the_cookie(signed_in):
    assert signed_in.post("/api/session/logout", json={}).status_code == 200
    assert list(signed_in.cookies.jar) == []


# ---- FM-2: uploads ---------------------------------------------------------------------------------------------
def test_a_signed_in_browser_sees_its_pictures(signed_in):
    name = "fm2picture.jpg"
    (main.UPLOAD_DIR / name).write_bytes(PICTURE)
    try:
        answer = signed_in.get(f"/api/uploads/{name}")
        assert answer.status_code == 200 and answer.content == PICTURE and answer.headers["content-type"] == "image/jpeg"
        assert answer.headers["content-security-policy"] == "default-src 'none'; sandbox" and answer.headers["x-content-type-options"] == "nosniff"
        assert "no-store" in answer.headers["cache-control"]
        for prefix in ("/api/uploads/", "/uploads/"):
            assert client().get(prefix + name).status_code == 401
            assert client().get(prefix + name, headers=TOKEN).status_code == 200
    finally:
        (main.UPLOAD_DIR / name).unlink(missing_ok=True)


@pytest.mark.parametrize("name", [
    "../security_config.py", "..%2fsecurity_config.py", "%2e%2e%2f.env", "..%5c.env", "C:%5cWindows%5cwin.ini", "a.html", "a.svg", "a.jpg%00.html",
    ".analysis_cache/" + "a" * 40 + ".jpg", "a.jpg::$DATA",
])
def test_nothing_else_can_be_read(name):
    answer = client().get("/api/uploads/" + name, headers=TOKEN)
    assert answer.status_code in (400, 404) and ":\\" not in answer.text


# ---- FM-2: stored results --------------------------------------------------------------------------------------
@pytest.fixture
def cache(tmp_path, monkeypatch):
    folder, out = tmp_path / "chosen-by-the-user", tmp_path / "out"
    out.mkdir()
    monkeypatch.setenv("URBANFLOW_RESULT_CACHE_DIR", str(folder))
    monkeypatch.setattr(video_tracker, "_RESULT_CACHE_ON", True)
    runs = []

    def analyse(path, direction, output_dir, *rest):
        runs.append(path)
        name = f"{path.stem}-{direction.lower()}-annotated.jpg"
        (output_dir / name).write_bytes(PICTURE)
        return {"direction": direction, "metrics": {"unique_vehicles": 7}, "effective_demand": 7, "detections": [], "annotated_filename": name}

    monkeypatch.setattr(video_tracker, "_analyse_directional_video_clip_impl", analyse)

    def run(name="v.mp4", content=b"video"):
        (tmp_path / name).write_bytes(content)
        return video_tracker.analyse_directional_video_clip(tmp_path / name, "North", out)

    run.folder, run.runs = folder, runs
    return run


def age(folder, hours):
    for path in folder.iterdir():
        os.utime(path, (time.time() - hours * 3600,) * 2)


def test_a_stored_result_ends_after_a_day_even_if_it_is_used(cache):
    cache()
    age(cache.folder, 23)
    cache()
    assert len(cache.runs) == 1
    assert all(time.time() - p.stat().st_mtime > 22 * 3600 for p in cache.folder.iterdir())  # use does not make it younger
    age(cache.folder, 25)
    cache()  # the cleanup has not run yet
    assert len(cache.runs) == 2
    age(cache.folder, 25)
    security_config.cleanup_storage(main.UPLOAD_DIR, main.REPORT_DIR)
    assert list(cache.folder.iterdir()) == []


def test_files_of_the_user_in_the_same_folder_are_never_deleted(cache, monkeypatch):
    monkeypatch.setattr(video_tracker, "_RESULT_CACHE_MAX_FILES", 2)
    cache.folder.mkdir()
    for i in range(5):
        (cache.folder / f"notes-{i}.json").write_text("{}")
    age(cache.folder, 1000)
    for i in range(4):
        cache(content=b"video %d" % i)
    assert len(list(cache.folder.glob("notes-*.json"))) == 5
    assert len(security_config.cached_results()) == 4  # two results, each with its picture


def test_names_say_nothing_about_the_video(cache):
    cache("secret-street.mp4")
    assert all(re.fullmatch(r"[0-9a-f]{40}\.(json|jpg)", p.name) for p in cache.folder.iterdir())


def test_a_linked_folder_is_not_filled(cache, tmp_path):
    """The cleanup never enters a link, so such results would stay for ever."""
    target = tmp_path / "elsewhere"
    target.mkdir()
    try:
        cache.folder.symlink_to(target, target_is_directory=True)
    except OSError:
        import _winapi
        _winapi.CreateJunction(str(target), str(cache.folder))
    assert cache()["effective_demand"] == 7
    assert list(target.iterdir()) == []


def test_cleanup_survives_a_file_that_disappears(cache, monkeypatch):
    cache()
    gone = cache.folder / ("f" * 40 + ".json")  # deleted by another program after the folder was listed
    real = security_config.cached_results
    monkeypatch.setattr(security_config, "cached_results", lambda: [gone, *real()])
    age(cache.folder, 25)
    security_config.cleanup_storage(main.UPLOAD_DIR, main.REPORT_DIR)
    assert real() == []


def test_many_jobs_and_cleanups_at_the_same_time(cache):
    def work(i):
        if i % 4 == 3:
            security_config.cleanup_storage(main.UPLOAD_DIR, main.REPORT_DIR)
            return 7
        return cache(f"v{i}.mp4", b"video %d" % (i % 3))["effective_demand"]

    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(work, range(40))) == [7] * 40
    assert not list(cache.folder.glob("tmp_*"))
    for path in cache.folder.glob("*.json"):
        assert json.loads(path.read_text(encoding="utf-8"))["effective_demand"] == 7


# ---- FM-3: emergency simulation --------------------------------------------------------------------------------
EMERGENCY = "/api/v1/corridor/emergency/simulate"


@pytest.fixture
def emergency(monkeypatch):
    monkeypatch.setattr(main, "enforce_rate_limit", lambda *a, **k: None)
    started = []
    installed = not isinstance(main.GLOBAL_CORRIDOR_RUNTIME, main._AddOnMissing)
    if installed:
        real = main.GLOBAL_CORRIDOR_RUNTIME.trigger_simulated_emergency
        monkeypatch.setattr(main.GLOBAL_CORRIDOR_RUNTIME, "trigger_simulated_emergency", lambda **k: started.append(k) or real(**k))

    def send(body):
        text = body if isinstance(body, str) else json.dumps(body)
        return client().post(EMERGENCY, content=text, headers={**TOKEN, "Content-Type": "application/json"})

    send.started, send.installed = started, installed
    return send


def needs_the_simulator(emergency):
    if not emergency.installed:  # wrong input is still refused with 400 there, see the two tests above
        pytest.skip("the corridor simulator is not part of this copy")


@pytest.mark.parametrize("value", [
    '"x"', "null", '"6"', '""', "true", "false", "NaN", "Infinity", "-Infinity", "1e999", "-1e999", "-0.001", "-5", "3600.001", "1" + "0" * 400, "[1]", "{}",
])
def test_a_wrong_arrival_time_is_refused_before_anything_starts(emergency, value):
    answer = emergency('{"eta_seconds": %s}' % value)
    assert answer.status_code == 400 and answer.json()["ok"] is False and "Traceback" not in answer.text
    assert emergency.started == []


@pytest.mark.parametrize("body", [
    "{", "[]", '"x"', "null", "1", '{"eta_seconds": }', {"source_junction": "INT_X"}, {"source_junction": None}, {"source_junction": 1},
    {"destination_route": []}, {"destination_route": "INT_A"}, {"destination_route": ["INT_A"] * 9}, {"destination_route": [None]},
    {"approach": "UP"}, {"approach": None}, {"eta": 5},
])
def test_other_wrong_fields_are_refused(emergency, body):
    assert emergency(body).status_code == 400 and emergency.started == []


@pytest.mark.parametrize("eta", [0, 0.5, 4, 6.0, 3600])
def test_correct_arrival_times_work(emergency, eta):
    needs_the_simulator(emergency)
    before = time.time()
    answer = emergency({"eta_seconds": eta, "approach": "south"})
    assert answer.status_code == 200 and emergency.started[0]["eta_seconds"] == eta and emergency.started[0]["approach"] == "SOUTH"
    arrival = answer.json()["event"]["estimated_arrival_time"]
    if isinstance(arrival, (int, float)):
        assert before + eta - 1 <= arrival <= time.time() + eta + 1


@pytest.mark.parametrize("body", ["", "{}"])
def test_without_an_arrival_time_the_documented_one_is_used(emergency, body):
    needs_the_simulator(emergency)
    assert emergency(body).status_code == 200 and emergency.started[0]["eta_seconds"] == 6.0


# --- FM-2: a stored answer does not bring a cancelled job back --------------------------------------------------------------------
@pytest.fixture
def stored(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(video_tracker, "_RESULT_CACHE_ON", True)
    monkeypatch.setattr(video_tracker, "result_cache_dir", lambda: cache)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    key = video_tracker._result_cache_key(video, "North", video_tracker.DEFAULT_SAMPLE_FPS, video_tracker.MAX_INFERENCE_DIMENSION, None)
    (cache / f"{key}.json").write_text(json.dumps({"direction": "North", "metrics": {"unique_vehicles": 3}, "effective_demand": 3, "detections": []}))
    (cache / f"{key}.jpg").write_bytes(b"jpg")
    monkeypatch.setattr(video_tracker, "_analyse_directional_video_clip_impl", lambda *a, **k: pytest.fail("analysed again"))
    return video, tmp_path / "out"


def test_the_stored_answer_is_still_used(stored):
    assert video_tracker.analyse_directional_video_clip(stored[0], "north", stored[1], cancellation_check=lambda: False)["effective_demand"] == 3


@pytest.mark.parametrize("cancelled_at", [1, 2])
def test_a_cancelled_job_gets_no_stored_answer(stored, cancelled_at):
    asked = []

    def check():
        asked.append(1)
        return len(asked) >= cancelled_at

    with pytest.raises(security_config.OperationCancelledError):
        video_tracker.analyse_directional_video_clip(stored[0], "north", stored[1], cancellation_check=check)
    assert not stored[1].exists(), "a picture was written for a cancelled job"
