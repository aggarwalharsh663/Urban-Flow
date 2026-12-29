# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-11 and UF-12 for the junction cameras of the VIT campus, which only this edition has."""
import json
import threading
import time

import httpx
import pytest

import main
import security_config
from services import detection, video_tracker
from tests.test_uf03_video_jobs import PICTURE, base_url, folders, limits, post  # noqa: F401
from tests.test_uf11_quotas import send_form, spooled  # noqa: F401

CHECK, COUNT = "/api/vit/camera-check", "/api/vit/camera-count"
FORM = {CHECK: {"session": "s", "camera": "J1:0"}, COUNT: {"zone": "[[0,0],[1,0],[1,1]]"}}


@pytest.mark.parametrize("path", [CHECK, COUNT])
def test_refused_before_the_picture_is_received(base_url, post, spooled, path):
    assert send_form(base_url, {}, 5_000_000, path).status_code == 401
    reader = security_config.generate_scoped_token("read")
    assert send_form(base_url, {"X-API-Token": reader}, 5_000_000, path).status_code == 403
    assert post(path, {"file": ("a.jpg", b"\0" * 12_000_000)}, **FORM[path]).status_code == 413
    assert spooled == [0]


@pytest.mark.parametrize("path,category", [(CHECK, "camera_check"), (COUNT, "camera_count")])
def test_each_camera_address_has_its_own_rate_limit(base_url, post, spooled, monkeypatch, path, category):
    seen = []

    def enforce(request, category="general"):
        seen.append(category)
        raise main.HTTPException(429, "Too many requests")

    monkeypatch.setattr(main, "enforce_rate_limit", enforce)
    assert send_form(base_url, post.headers, 5_000_000, path).status_code == 429
    assert seen == [category] and spooled == [0]


def test_a_check_works_with_and_without_a_picture(post):
    assert post(CHECK, {"file": ("a.jpg", PICTURE)}, **FORM[CHECK]).status_code == 200
    without = post(CHECK, {"unused": ("", b"")}, **FORM[CHECK])
    assert without.status_code == 200 and without.json()["status"] == "offline"


def test_busy_detection_answers_429(post, monkeypatch):
    monkeypatch.setattr(main.GLOBAL_INFERENCE_MANAGER, "acquire", lambda timeout: False)
    answer = post(COUNT, {"file": ("a.jpg", PICTURE)}, **FORM[COUNT])
    assert answer.status_code == 429 and answer.headers["retry-after"] == "5"


def test_counting_does_not_wait_for_ever_for_the_model(post, limits, monkeypatch):
    """UF-13: another job holds the model."""
    limits(image_timeout=1)
    lock = threading.Lock()
    monkeypatch.setattr(detection, "_get_model", lambda *_: object())
    monkeypatch.setattr(detection, "_inference_lock", lock)
    with lock:
        started = time.monotonic()
        answer = post(COUNT, {"file": ("a.jpg", PICTURE)}, zone="[[0,0],[1,0],[1,1]]")
    assert answer.status_code == 504 and time.monotonic() - started < 10
    assert main.GLOBAL_INFERENCE_MANAGER.acquire(timeout=0)
    main.GLOBAL_INFERENCE_MANAGER.release()


def test_counting_areas_saved_at_the_same_time(tmp_path, monkeypatch):
    path = tmp_path / "geometry" / "camera_geometry.json"
    path.parent.mkdir()
    monkeypatch.setenv("URBANFLOW_CAMERA_GEOMETRY", str(path))
    zone, errors = [[0, 0], [1, 0], [1, 1]], []

    def save(direction):
        try:
            for _ in range(10):
                video_tracker.save_approach_zone(direction, zone)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=save, args=(d,)) for d in main.DIRECTIONS]
    [t.start() for t in threads], [t.join() for t in threads]
    assert not errors and set(json.loads(path.read_text())) == set(main.DIRECTIONS)
    assert [p.name for p in path.parent.iterdir()] == [path.name]
