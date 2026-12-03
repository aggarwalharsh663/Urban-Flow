# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Security hardening checks: non-ASCII tokens, no-store caching, strict CORS headers."""
from security_config import get_token_scopes, safe_equals, verify_api_token, verify_media_ticket
import ipc_worker


def test_safe_equals_handles_non_ascii_and_types():
    assert safe_equals("abc", "abc")
    assert not safe_equals("abc", "abd")
    assert not safe_equals("tökén", "token")
    assert not safe_equals(None, "x")


def test_non_ascii_token_is_rejected_not_crashing():
    assert verify_api_token("päss☃word") is False
    assert get_token_scopes("päss☃word") == set()
    assert verify_media_ticket("a.jpg", "123☃_abc") is False


def test_ipc_rejects_non_ascii_token_cleanly():
    ok, err = ipc_worker.verify_ipc_auth({"action": "health", "token": "töken☃"})
    assert ok is False and "Unauthorized" in err


def test_motorcycle_next_to_car_is_not_dropped_as_duplicate():
    from services.video_tracker import _is_same_vehicle
    car = {"box": [100, 100, 300, 260], "class": "car"}
    bike_inside = {"box": [150, 160, 215, 255], "class": "motorcycle"}
    assert _is_same_vehicle(bike_inside, car) is False
    # genuinely the same object detected twice as the same class is still merged
    car_dup = {"box": [105, 102, 298, 258], "class": "car"}
    assert _is_same_vehicle(car_dup, car) is True
