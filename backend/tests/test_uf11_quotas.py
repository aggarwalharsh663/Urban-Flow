# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-11: limits for requests, uploads, jobs, reports and cached results. No detection model is needed.

The web server, the uploads, the threads and the files are real, see test_uf03_video_jobs.py, which also tests
timeouts, the waiting queue and the cleanup after failed, finished and stopped jobs.
"""
import json
import os
import queue
import shutil
import socket
import tempfile
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import starlette.formparsers

import ipc_worker
import main
import request_limits
import security_config
from security_config import OperationCancelledError
from services import analysis_jobs, video_tracker
from services.analysis_jobs import JobLimits
from tests.test_uf03_video_jobs import CLIP, IMAGE, MULTI, PICTURE, VIDEO, analyser, base_url, folders, idle, limits, post, until, uploads  # noqa: F401

COUNTS = {"counts": {"North": 5, "South": 5, "East": 5, "West": 5}}


@pytest.fixture
def spooled(monkeypatch):
    """Counts the bytes that uploads write into the temporary folder."""
    written = [0]

    class Counting(tempfile.SpooledTemporaryFile):
        def write(self, data):
            written[0] += len(data)
            return super().write(data)

    monkeypatch.setattr(starlette.formparsers, "SpooledTemporaryFile", Counting)
    return written


def form(size):
    """An upload without Content-Length: only counting while it arrives can stop it."""
    yield b'--xyz\r\nContent-Disposition: form-data; name="file"; filename="a.mp4"\r\nContent-Type: video/mp4\r\n\r\n'
    for _ in range(size // 65536):
        yield b"\0" * 65536
    yield b"\r\n--xyz--\r\n"


def send_form(base_url, headers, size, path=VIDEO):
    headers = {"Host": "127.0.0.1:8000", "Content-Type": "multipart/form-data; boundary=xyz", **headers}
    return httpx.post(base_url + path, headers=headers, content=form(size), timeout=30)


# ---- size ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path,files", [
    (IMAGE, {"file": ("a.jpg", PICTURE)}), (VIDEO, None), (MULTI, None),
])
def test_normal_uploads_work(post, limits, analyser, path, files):
    runner, _ = limits(), analyser()
    assert post(path, files).status_code == 200
    assert idle(runner) and runner.status()["uploads"] == 0 and uploads()


@pytest.mark.parametrize("path", [IMAGE, VIDEO, MULTI])
def test_nothing_is_stored_for_a_stranger(base_url, limits, spooled, path):
    limits()
    assert send_form(base_url, {}, 5_000_000, path).status_code == 401
    token = security_config.generate_scoped_token("read")
    assert send_form(base_url, {"X-API-Token": token}, 5_000_000, path).status_code == 403
    assert spooled == [0] and uploads() == []


def test_oversized_uploads(base_url, post, limits, spooled, monkeypatch):
    runner = limits()
    monkeypatch.setattr(main, "MAX_UPLOAD_SIZE_BYTES", 1024 * 1024)  # and 1 MB for the rest of the form
    declared = post(VIDEO, {"file": ("a.mp4", b"\0" * 4_000_000)})
    assert declared.status_code == 413 and spooled == [0]
    assert declared.json()["error"] == "The request exceeds the 1 MB limit."
    arriving = send_form(base_url, post.headers, 10_000_000)
    assert arriving.status_code == 413 and spooled[0] <= 2 * 1024 * 1024
    assert idle(runner) and runner.status()["uploads"] == 0 and uploads() == []


def test_four_videos_must_fit_into_the_storage(post, limits, spooled, monkeypatch):
    limits()
    monkeypatch.setattr(main, "MAX_STORAGE_BYTES", 1024 * 1024)
    assert post(MULTI, {"north_file": ("n.mp4", b"\0" * 3_000_000)}).status_code == 413 and spooled == [0]


@pytest.mark.parametrize("path", ["/api/simulate", "/api/calculate-signal-plan", "/api/session/login", "/api/vit/control"])
def test_json_messages_are_small(base_url, post, path):
    big = httpx.post(base_url + path, headers=post.headers, json={"x": "a" * 300_000})
    assert big.status_code == 413 and big.json()["error"] == "The request exceeds the 256 KB limit."


def test_the_largest_normal_message_fits(base_url, post):
    approach = {"from_deg": 123.456789012, "vehicles": 499, "stopped": 499, "wait_seconds": 99999.123456789, "emergency": False}
    network = {"junctions": [{"id": f"J{i}", "name": "n" * 100, "current": 0, "elapsed": 999999.123456789, "approaches": [approach] * 8}
                             for i in range(64)]}
    assert len(json.dumps(network)) < request_limits.MAX_JSON_BYTES / 2
    assert httpx.post(base_url + "/api/vit/control", headers=post.headers, json=network).status_code == 200


def test_every_changing_route_has_the_limits():
    routes = [r for r in main.app.routes if getattr(r, "methods", None) and r.methods - {"GET", "HEAD", "OPTIONS"}]
    assert len(routes) > 15 and all(type(r).__name__ == "LimitedRoute" for r in routes)
    forms = {r.path for r in routes if any("Form" in type(p.field_info).__name__ or "File" in type(p.field_info).__name__ for p in r.dependant.body_params)}
    assert forms == set(main.UPLOAD_LIMITS) >= {IMAGE, VIDEO, MULTI}


@pytest.mark.parametrize("value", ["-5", "1e3", "abc", "\u00b2"])
def test_invalid_content_length(value):
    request = SimpleNamespace(headers={"content-length": value})
    with pytest.raises(main.HTTPException) as error:
        request_limits.declared_size(request)
    assert error.value.status_code == 400


def test_a_body_that_never_ends_arriving(base_url, post, limits, monkeypatch):
    runner = limits(max_jobs=1)
    monkeypatch.setattr(request_limits, "IDLE_SECONDS", 0.3)
    monkeypatch.setattr(request_limits, "_DISCARD_SECONDS", 0.1)
    host, port = base_url[7:].split(":")
    with socket.create_connection((host, int(port)), timeout=10) as client:
        client.sendall(f"POST {VIDEO} HTTP/1.1\r\nHost: 127.0.0.1:8000\r\nX-API-Token: {post.headers['X-API-Token']}\r\n"
                       "Content-Type: multipart/form-data; boundary=xyz\r\nContent-Length: 5000\r\n\r\n--xyz\r\n".encode())
        assert b" 408 " in client.recv(200)
    assert until(lambda: runner.status()["uploads"] == 0)


# ---- number of requests ----------------------------------------------------------------------------------------
def test_repeated_uploads_get_429_before_they_are_received(base_url, post, limits, spooled, monkeypatch):
    limits()
    limiter = security_config.SlidingWindowRateLimiter()

    def enforce(request, category="general"):
        if category == "inference" and not limiter.is_allowed("me", 2, 60)[0]:
            raise main.HTTPException(429, "Too many requests", headers={"Retry-After": "60"})

    monkeypatch.setattr(main, "enforce_rate_limit", enforce)
    assert [send_form(base_url, post.headers, 65536).status_code for _ in range(2)] == [400, 400]
    before = spooled[0]
    answer = send_form(base_url, post.headers, 5_000_000)
    assert answer.status_code == 429 and answer.headers["retry-after"] == "60" and spooled[0] == before


def test_no_more_uploads_than_jobs_that_can_run_or_wait(base_url, post, limits, analyser, spooled):
    runner, fake = limits(max_jobs=1, max_queued=1, queue_wait=60), analyser(seconds=60)
    threads = []
    for n in (1, 2):
        threads.append(threading.Thread(target=post, args=(VIDEO,)))
        threads[-1].start()
        assert until(lambda: runner.status()["uploads"] == n)
    assert until(lambda: fake.running and runner.status()["waiting"] == 1)
    before = spooled[0]
    refused = send_form(base_url, post.headers, 5_000_000)
    assert refused.status_code == 429 and refused.json()["code"] == "capacity_exhausted" and refused.headers["retry-after"]
    assert spooled[0] == before
    fake.seconds = 0
    [t.join() for t in threads]
    assert fake.calls == 2 and idle(runner) and runner.status()["uploads"] == 0
    assert post(VIDEO).status_code == 200  # everything is free again


def test_the_same_video_is_not_analysed_twice_at_once(post, limits, analyser):
    runner, fake = limits(max_jobs=3), analyser(seconds=60)
    same = {"file": ("road.mp4", CLIP)}
    first = threading.Thread(target=post, args=(VIDEO, same))
    first.start()
    assert until(lambda: fake.running == 1)
    refused = post(VIDEO, {"file": ("other_name.mp4", CLIP)})
    assert refused.status_code == 409 and refused.json()["code"] == "duplicate_analysis"
    another = threading.Thread(target=post, args=(VIDEO,))
    another.start()
    assert until(lambda: fake.running == 2)
    fake.seconds = 0
    first.join(), another.join()
    assert idle(runner) and post(VIDEO, same).status_code == 200


def test_a_failed_job_frees_its_work(post, limits, analyser):
    runner, same = limits(), {"file": ("road.mp4", CLIP)}
    analyser(error=RuntimeError("x"))
    assert post(VIDEO, same).status_code == 500
    assert idle(runner) and uploads() == [] and runner.status()["uploads"] == 0
    analyser()
    assert post(VIDEO, same).status_code == 200


# ---- disk ------------------------------------------------------------------------------------------------------
def test_no_upload_without_free_disk_space(post, limits, spooled, monkeypatch):
    runner = limits()
    monkeypatch.setattr(analysis_jobs.shutil, "disk_usage", lambda _: SimpleNamespace(free=analysis_jobs.MIN_FREE_DISK_BYTES + 1000))
    answer = post(VIDEO)
    assert answer.status_code == 507 and answer.json()["code"] == "disk_full"
    assert spooled == [0] and runner.status()["uploads"] == 0


def test_admitted_uploads_share_the_free_space(limits, monkeypatch):
    runner = limits(max_jobs=5)
    monkeypatch.setattr(analysis_jobs.shutil, "disk_usage", lambda _: SimpleNamespace(free=analysis_jobs.MIN_FREE_DISK_BYTES + 5000))
    with runner.admit(2000):
        with pytest.raises(analysis_jobs.AnalysisError) as error, runner.admit(2000):
            pass
        assert error.value.status_code == 507
    with runner.admit(2000):
        pass


@pytest.mark.parametrize("where", ["form", "analysis"])
def test_disk_full_while_writing(post, limits, analyser, monkeypatch, where):
    runner = limits()
    full = OSError(28, r"No space left on device: C:\secret\place")
    analyser(error=full if where == "analysis" else None)
    if where == "form":
        class Full(tempfile.SpooledTemporaryFile):
            def write(self, data):
                raise full
        monkeypatch.setattr(starlette.formparsers, "SpooledTemporaryFile", Full)
    answer = post(VIDEO)
    assert answer.status_code == 507 and "secret" not in answer.text
    assert idle(runner) and uploads() == []


# ---- stored files ----------------------------------------------------------------------------------------------
def test_simulations_cannot_pile_up_reports(base_url, post, monkeypatch):
    monkeypatch.setattr(security_config, "MAX_REPORTS_COUNT", 5)
    ids = [httpx.post(base_url + "/api/simulate", headers=post.headers, json=COUNTS).json()["report_id"] for _ in range(9)]
    assert len(list(main.REPORT_DIR.glob("*.json"))) == 5
    assert (main.REPORT_DIR / f"{ids[-1]}.json").is_file() and not (main.REPORT_DIR / f"{ids[0]}.json").exists()


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("URBAN_FLOW_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("URBANFLOW_RESULT_CACHE_DIR", raising=False)
    monkeypatch.setattr(video_tracker, "_RESULT_CACHE_ON", True)
    calls = []

    def analyse(path, direction, output_dir, *rest):
        calls.append(path)
        name = f"{path.stem}-{direction.lower()}-annotated.jpg"
        (output_dir / name).write_bytes(PICTURE)
        return {
            "direction": direction, "metrics": {"unique_vehicles": 7}, "effective_demand": 7, "detections": [],
            "annotated_filename": name,
        }

    monkeypatch.setattr(video_tracker, "_analyse_directional_video_clip_impl", analyse)
    return SimpleNamespace(folder=tmp_path / ".analysis_cache", calls=calls)


def test_the_same_video_again_uses_the_stored_result(cache, monkeypatch):
    def analyse(name, content=b"same"):
        path = main.UPLOAD_DIR / name
        path.write_bytes(content)
        return video_tracker.analyse_directional_video_clip(path, "North", main.UPLOAD_DIR)

    first, second = analyse("a.mp4"), analyse("b.mp4")
    assert len(cache.calls) == 1 and first["effective_demand"] == second["effective_demand"] == 7
    assert first["annotated_filename"] != second["annotated_filename"]  # no file is shared by two jobs
    assert (main.UPLOAD_DIR / second["annotated_filename"]).read_bytes() == PICTURE
    analyse("c.mp4", b"another video")
    assert len(cache.calls) == 2
    monkeypatch.setenv("URBANFLOW_BLUR_TEST", "1")  # any setting can change the picture
    analyse("d.mp4")
    assert len(cache.calls) == 3


def test_stored_results_count_and_are_removed_first(cache, tmp_path):
    cache.folder.mkdir()
    entry, foreign, upload = cache.folder / ("a" * 40 + ".jpg"), cache.folder / "holiday.jpg", main.UPLOAD_DIR / "u.mp4"
    for path in (entry, foreign, upload):
        path.write_bytes(b"x" * 1000)
    manager = security_config.StorageManager(main.UPLOAD_DIR, main.REPORT_DIR, max_bytes=2500)
    assert manager.calculate_usage() == 2000
    assert manager.reserve(1200)[0]
    assert not entry.exists() and upload.exists() and foreign.exists()
    entry.write_bytes(b"x")
    os.utime(entry, (time.time() - 25 * 3600,) * 2)
    security_config.cleanup_storage(main.UPLOAD_DIR, main.REPORT_DIR)
    assert not entry.exists() and foreign.exists()


# ---- restart and settings --------------------------------------------------------------------------------------
def test_limits_survive_a_restart(tmp_path):
    """The number of requests and the used space are on the disk. Places of jobs end with the process."""
    path = tmp_path / "limits.sqlite3"
    assert all(security_config.ProcessSharedRateLimiter(path).is_allowed("me", 3, 60)[0] for _ in range(3))
    allowed, wait = security_config.ProcessSharedRateLimiter(path).is_allowed("me", 3, 60)
    assert not allowed and wait > 0
    (main.UPLOAD_DIR / "kept.mp4").write_bytes(b"x" * 900)
    again = security_config.StorageManager(main.UPLOAD_DIR, main.REPORT_DIR, max_bytes=1000, data_dir=tmp_path / "none")
    again.mark_active(main.UPLOAD_DIR / "kept.mp4")
    assert again.calculate_usage() >= 900 and not again.reserve(200)[0]


def test_the_server_cleans_up_by_itself(monkeypatch):
    from fastapi.testclient import TestClient
    ran = threading.Event()
    calls = []

    def clean(*_):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("one failure must not end it")
        ran.set()

    monkeypatch.setattr(main, "cleanup_storage", clean)
    monkeypatch.setattr(main, "CLEANUP_SECONDS", 0.05)
    monkeypatch.setattr(main, "warmup_model", lambda **_: True)
    with TestClient(main.app):
        assert ran.wait(10)


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "nan", "inf", "1e9"])
def test_invalid_settings_never_switch_a_limit_off(monkeypatch, bad):
    names = ("MAX_CONCURRENT_JOBS", "QUEUE_WAIT_SECONDS", "IMAGE_TIMEOUT_SECONDS", "VIDEO_TIMEOUT_SECONDS", "MULTI_VIDEO_TIMEOUT_SECONDS")
    for name in names:
        monkeypatch.setenv("URBANFLOW_" + name, bad)
    monkeypatch.setenv("URBANFLOW_MAX_QUEUED_JOBS", bad if bad != "0" else "-3")
    expected = JobLimits() if bad != "0" else JobLimits(queue_wait=0)  # waiting 0 seconds is allowed
    assert JobLimits.from_env() == expected


# ---- desktop app -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("multi", [False, True])
def test_the_desktop_worker_has_the_same_time_limit(monkeypatch, tmp_path, multi):
    monkeypatch.setattr(ipc_worker, "UPLOAD_DIR", main.UPLOAD_DIR)
    monkeypatch.setattr(ipc_worker, "REPORT_DIR", main.REPORT_DIR)
    monkeypatch.setattr(ipc_worker, "LIMITS", JobLimits(video_timeout=0.5, multi_video_timeout=0.5))

    def slow(source, output_dir, cancellation_check=None, sample_fps=2.0):
        while not cancellation_check():
            time.sleep(0.01)
        raise OperationCancelledError("stopped")

    monkeypatch.setattr(ipc_worker, "analyse_video", slow)
    monkeypatch.setattr(ipc_worker, "analyse_multi_directional_videos", slow)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(CLIP)
    data = {"videos": {"north": str(clip)}} if multi else {"file_path": str(clip)}
    answer = ipc_worker.process_ipc_request({
        "id": "r1", "action": "analyse-multi-video" if multi else "analyse-video", "data": data,
        "token": security_config.get_or_create_api_token(),
    })
    assert not answer["ok"] and "timed out after 0.5 seconds" in answer["error"]
    assert uploads() == [] and clip.is_file()


def test_the_desktop_worker_has_a_short_queue(monkeypatch, capsys):
    monkeypatch.setattr(ipc_worker, "LIMITS", JobLimits(max_queued=2))
    monkeypatch.setattr(ipc_worker, "warmup_model", lambda **_: True)
    monkeypatch.setattr(ipc_worker, "configure_pytorch_threads", lambda: None)
    monkeypatch.setattr(ipc_worker, "cleanup_storage", lambda *_: None)
    monkeypatch.setattr(ipc_worker, "APPROVED_SOURCE_DIRS", None)
    started, go = threading.Event(), threading.Event()

    def process(request):
        started.set()
        go.wait(10)
        return {"id": request["id"], "ok": True}

    monkeypatch.setattr(ipc_worker, "process_ipc_request", process)

    def lines():
        yield json.dumps({"id": "0", "action": "analyse-video"})
        started.wait(10)
        for i in range(1, 6):
            yield json.dumps({"id": str(i), "action": "analyse-video"})
        go.set()

    monkeypatch.setattr(ipc_worker.sys, "stdin", lines())
    monkeypatch.setattr(ipc_worker, "APP_GONE", threading.Event())  # main() sets it at the end
    ipc_worker.main()
    answers = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    answers = {a["id"]: a for a in answers if "id" in a}
    assert [answers[str(i)]["ok"] for i in range(6)] == [True, True, True, False, False, False]
    assert "Too many requests" in answers["5"]["error"]
