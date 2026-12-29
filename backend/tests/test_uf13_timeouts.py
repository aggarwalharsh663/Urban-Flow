# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
UF-13: no thread, job or server that goes on for ever.

`obeys=False` stands for a call that hangs inside a video library: it does not notice that its job was stopped.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import wait
from pathlib import Path

import httpx
import numpy as np
import pytest

import ipc_worker
import main
from services import analysis_jobs, detection
from services.worker_threads import Workers, start_worker
from tests.test_uf03_video_jobs import (  # noqa: F401
    CLIP, VIDEO, Analyser, OperationCancelledError, analyser, assert_clean, base_url, folders, idle, limits, post, together, until, uploads,
)

BACKEND = Path(main.__file__).parent
SIMULATOR = BACKEND.parent / "simulator" / "main" / "game.py"
TOKEN = "test-ipc-session-0123456789-abcdefghijkl"


@pytest.fixture
def soon(monkeypatch):
    """Do not wait a minute before a job is given up."""
    monkeypatch.setattr(analysis_jobs, "GIVE_UP_SECONDS", 0.5)
    monkeypatch.setattr(ipc_worker, "GIVE_UP_SECONDS", 0.5)


# ---- the web server --------------------------------------------------------------------------------------------
def test_normal_analysis(post, limits, analyser, soon):
    runner = limits(video_timeout=5)
    analyser(seconds=0.2)
    assert post(VIDEO).status_code == 200 and idle(runner)
    time.sleep(0.7)
    assert runner.status()["given_up"] == 0


def test_a_hanging_job_frees_its_slot_but_not_its_files(post, limits, analyser, soon):
    runner, hanging = limits(max_jobs=1, video_timeout=2), analyser(seconds=30, obeys=False)
    answer = post(VIDEO)
    assert answer.status_code == 504 and answer.json()["code"] == "analysis_timeout"
    assert_clean(answer)
    assert runner.status()["active"] == 1  # it may still end
    assert until(lambda: runner.status() == {**runner.status(), "active": 0, "given_up": 1})
    files = uploads()
    assert files and hanging.running == 1

    analyser()  # the next analysis works again
    assert post(VIDEO).status_code == 200
    assert set(files) < set(uploads()), "files of the hanging job must stay as long as it uses them"

    hanging.seconds = 0
    assert until(lambda: runner.status()["given_up"] == 0)
    assert until(lambda: not set(files) & set(uploads()))
    assert runner._slots._semaphore._value == 1, "the slot was freed twice"


def test_the_number_of_hanging_jobs_is_limited(post, limits, analyser, soon, monkeypatch):
    runner, hanging = limits(max_jobs=1, video_timeout=2), analyser(seconds=60, obeys=False)
    assert post(VIDEO).status_code == 504 and until(lambda: runner.status()["given_up"] == 1)
    assert post(VIDEO).status_code == 504 and until(lambda: runner.status()["overdue"] == 1)
    answers = [post(VIDEO) for _ in range(5)]
    assert {(a.status_code, a.json()["code"]) for a in answers} == {(503, "analysis_stuck")}
    assert hanging.running == 2, "refused requests must not start threads"
    hanging.seconds = 0
    assert idle(runner) and until(lambda: uploads() == [])
    analyser()
    assert post(VIDEO).status_code == 200


def test_the_same_video_can_be_sent_again_after_a_job_was_given_up(post, limits, analyser, soon):
    runner, hanging = limits(max_jobs=1, video_timeout=2), analyser(seconds=30, obeys=False)
    files = {"file": ("a.mp4", CLIP + b"same")}
    assert post(VIDEO, files).status_code == 504 and until(lambda: runner.status()["given_up"] == 1)
    again = analyser(seconds=3)
    second = []
    thread = threading.Thread(target=lambda: second.append(post(VIDEO, files)))
    thread.start()
    assert until(lambda: again.running == 1)
    hanging.seconds = 0  # the end of the old job must not remove the claim of the new one
    assert until(lambda: runner.status()["given_up"] == 0)
    assert len(runner._work) == 1
    again.seconds = 0
    thread.join(10)
    assert second[0].status_code == 200


def test_after_the_stop_signal_no_job_starts(post, limits, analyser):
    runner, fake = limits(max_jobs=1, max_queued=3, queue_wait=20), analyser(seconds=20, obeys=False)
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(post(VIDEO))) for _ in range(2)]
    for t in threads:
        t.start()
    assert until(lambda: runner.status()["waiting"] == 1 and fake.running)
    started = time.monotonic()
    runner.cancel_all()
    for t in threads:
        t.join(5)
    assert time.monotonic() - started < 3, "a hanging job must not hold up its request"
    assert sorted(a.json()["code"] for a in answers) == ["analysis_cancelled", "shutting_down"]
    assert post(VIDEO).status_code == 503 and fake.calls == 1
    fake.seconds = 0
    assert idle(runner)
    runner.open()
    assert post(VIDEO).status_code == 200


SERVER = """
import sys, time, uvicorn, main
def fake(path, out, cancellation_check=None, **_):
    print("STARTED", flush=True)
    end = time.monotonic() + 60
    while time.monotonic() < end and (sys.argv[2] == "hangs" or not cancellation_check()):
        time.sleep(0.05)
    raise main.InvalidMediaError("stopped")
main.analyse_video, main.warmup_model, main.SHUTDOWN_SECONDS = fake, lambda **_: True, 2
uvicorn.run(main.app, host="127.0.0.1", port=int(sys.argv[1]), log_level="critical", proxy_headers=False)
"""


@pytest.mark.parametrize("kind", ["obeys", "hangs"])
def test_a_running_job_does_not_keep_a_stopped_server_alive(tmp_path, kind):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    token = "server-test-0123456789-ABCDEFGHIJKLMNOPQRS"
    env = {**os.environ, "URBAN_FLOW_DATA_DIR": str(tmp_path), "URBAN_FLOW_API_TOKEN": token}
    flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {}
    server = subprocess.Popen([sys.executable, "-B", "-c", SERVER, str(port), kind], cwd=BACKEND, env=env, stdout=subprocess.PIPE, text=True, **flags)
    try:
        def ready():
            try:
                return httpx.get(f"http://127.0.0.1:{port}/api/health", headers={"Host": "127.0.0.1:8000"}, timeout=1)
            except httpx.HTTPError:
                return None
        assert until(ready, 60)
        answers = []
        client = threading.Thread(target=lambda: answers.append(httpx.post(
            f"http://127.0.0.1:{port}{VIDEO}", files={"file": ("a.mp4", CLIP)}, timeout=50,
            headers={"Host": "127.0.0.1:8000", "X-API-Token": token})), daemon=True)
        client.start()
        assert server.stdout.readline().strip() == "STARTED"
        server.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGTERM)
        server.wait(15)
        client.join(5)
        assert answers[0].status_code == 503
        if kind == "obeys":
            assert not list((tmp_path / "uploads").glob("*.mp4"))
    finally:
        server.kill()
        server.stdout.close()


# ---- the detection model ---------------------------------------------------------------------------------------
class Model:
    names = {}

    def __init__(self, hangs=False):
        self.hangs, self.started, self.release, self.calls = hangs, threading.Event(), threading.Event(), 0

    def predict(self, *args, **kwargs):
        self.calls += 1
        self.started.set()
        if self.hangs:
            self.release.wait(30)
        return [type("Result", (), {"boxes": [], "names": {}})()]


FRAME = np.random.default_rng(1).integers(0, 255, (300, 300, 3), np.uint8)


@pytest.fixture
def hanging_model(monkeypatch):
    """A stopped job that hangs inside the model."""
    raw = Model(hangs=True)
    monkeypatch.setattr(detection, "_inference_lock", threading.RLock())
    monkeypatch.setattr(detection, "_model_user", None)
    model = detection.ThreadSafeYOLO(raw)
    monkeypatch.setattr(detection, "_model", model)
    stopped = threading.Event()
    job = start_worker(detection._detect_candidates, FRAME, model=model, cancellation_check=stopped.is_set, name="hanging")
    assert raw.started.wait(5)
    yield model, raw, stopped, job
    raw.release.set()
    wait([job], 5)


def test_a_stopped_job_does_not_wait_for_the_model(hanging_model):
    model, *_ = hanging_model
    end = time.monotonic() + 0.5
    waiting = start_worker(detection._detect_candidates, FRAME, model=model, cancellation_check=lambda: time.monotonic() > end, name="waiting")
    with pytest.raises(OperationCancelledError):
        waiting.result(3)


def test_other_jobs_go_on_when_one_hangs_in_the_model(hanging_model, monkeypatch):
    model, raw, stopped, job = hanging_model
    fresh = Model()
    monkeypatch.setattr(detection, "_load_model", lambda: fresh)
    waiting = start_worker(detection._detect_candidates, FRAME, model=model, cancellation_check=lambda: False, name="waiting")
    assert detection.recover_model(0) is False, "a job that was not stopped must not lose the model"
    stopped.set()
    assert detection.recover_model(60) is False, "it may still end by itself"
    assert not waiting.done()
    assert detection.recover_model(0) is True
    waiting.result(5)
    assert fresh.calls and raw.calls == 1
    raw.release.set()  # the hanging one comes back late and must not disturb the others
    with pytest.raises(OperationCancelledError):
        job.result(5)
    detection._detect_candidates(FRAME, model=model)
    assert detection._model_user is None and detection.recover_model(0) is False


def test_threads_are_limited_and_cannot_keep_the_program_alive():
    running, peak, lock = [0], [0], threading.Lock()

    def work():
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return threading.current_thread().daemon
    workers = Workers(2, "test")
    assert all(f.result(5) for f in [workers.submit(work) for _ in range(6)]) and peak[0] == 2


# ---- the desktop worker ----------------------------------------------------------------------------------------
@pytest.fixture
def desktop(tmp_path, monkeypatch, folders):
    monkeypatch.setenv("URBAN_FLOW_IPC_TOKEN", TOKEN)
    monkeypatch.setattr(ipc_worker, "UPLOAD_DIR", main.UPLOAD_DIR)
    monkeypatch.setattr(ipc_worker, "REPORT_DIR", main.REPORT_DIR)
    monkeypatch.setattr(ipc_worker, "APPROVED_SOURCE_DIRS", (main.UPLOAD_DIR,), raising=False)
    monkeypatch.setattr(ipc_worker, "_hanging", [])
    monkeypatch.setattr(ipc_worker, "LIMITS", analysis_jobs.JobLimits(max_jobs=1, video_timeout=2))
    source = main.UPLOAD_DIR / "source.mp4"
    source.write_bytes(CLIP)

    def send(fake, request_id="r1"):
        monkeypatch.setattr(ipc_worker, "analyse_video", fake)
        return ipc_worker.run_analysis(
            {"id": request_id, "action": "analyse-video", "token": TOKEN, "scope": "inference:write", "data": {"file_path": str(source)}}
        )
    return send


def test_the_desktop_worker_survives_a_hanging_analysis(desktop, soon):
    assert desktop(Analyser())["ok"] is True
    hanging = Analyser(seconds=30, obeys=False)
    answer = desktop(hanging, "r2")
    assert answer["ok"] is False and "timed out" in answer["error"]
    refused = desktop(Analyser(), "r3")
    assert refused["ok"] is False and "restart" in refused["error"]
    hanging.seconds = 0
    assert until(lambda: ipc_worker._hanging[0].done())
    assert desktop(Analyser(), "r4")["ok"] is True


def test_a_crash_in_the_analysis_does_not_end_the_desktop_worker(desktop):
    answer = desktop(Analyser(error=SystemExit("stop")))
    assert answer["ok"] is False and "Internal error" in answer["error"]
    assert desktop(Analyser(), "r2")["ok"] is True


WORKER = """
import pathlib, sys, time, ipc_worker as w
w.UPLOAD_DIR = w.REPORT_DIR = pathlib.Path(sys.argv[1])
def fake(path, out, cancellation_check=None, **_):
    print("STARTED", file=sys.stderr, flush=True)
    while not cancellation_check():
        time.sleep(0.05)
    raise w.OperationCancelledError("x")
w.analyse_video, w.warmup_model = fake, lambda **_: True
w.main()
"""


def test_the_desktop_worker_stops_when_its_app_is_gone(tmp_path):
    tmp_path = tmp_path / "app"
    (tmp_path / "uploads").mkdir(parents=True)
    source = tmp_path / "uploads" / "a.mp4"
    source.write_bytes(CLIP)
    env = {**os.environ, "URBAN_FLOW_DATA_DIR": str(tmp_path), "URBAN_FLOW_IPC_TOKEN": TOKEN}
    worker = subprocess.Popen([sys.executable, "-B", "-c", WORKER, str(source.parent)], cwd=BACKEND, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    limit = threading.Timer(40, worker.kill)
    limit.start()
    try:
        for i in range(3):
            worker.stdin.write(json.dumps({
                "id": f"r{i}", "action": "analyse-video", "token": TOKEN, "scope": "inference:write", "data": {"file_path": str(source)}}) + "\n")
        worker.stdin.flush()
        for line in worker.stderr:
            if line.strip() == "STARTED":
                break
        else:
            pytest.fail("the worker did not start the analysis")
        worker.stdin.close()
        rest = worker.stderr.read()
        worker.wait(10)
        assert worker.returncode == 0 and "STARTED" not in rest, "a waiting video was analysed for nobody"
    finally:
        limit.cancel()
        worker.kill()
        worker.stderr.close()


# ---- the simulator ---------------------------------------------------------------------------------------------
@pytest.mark.skipif(not SIMULATOR.is_file(), reason="the simulator add-on is not part of this edition")
def test_the_simulator_limits_its_connections(monkeypatch):
    import importlib.util
    from http.server import BaseHTTPRequestHandler
    monkeypatch.syspath_prepend(str(SIMULATOR.parents[1]))
    spec = importlib.util.spec_from_file_location("uf13_game", SIMULATOR)
    game = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "uf13_game", game)
    spec.loader.exec_module(game)
    monkeypatch.setattr(game, "MAX_CONNECTIONS", 3)
    server = game.GameServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    before, sockets = threading.active_count(), []
    try:
        for _ in range(10):
            sockets.append(socket.create_connection(server.server_address, timeout=5))
        assert until(lambda: threading.active_count() - before == 3)
        time.sleep(0.2)
        assert threading.active_count() - before == 3
        for s in sockets:
            s.close()
        assert until(lambda: threading.active_count() == before)
        with socket.create_connection(server.server_address, timeout=5) as s:
            s.sendall(b"GET / HTTP/1.0\r\n\r\n")
            assert s.recv(100).startswith(b"HTTP/1.0 501")  # answered again
    finally:
        server.shutdown()
        server.server_close()
