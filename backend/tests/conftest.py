# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import pytest
from security_config import GLOBAL_RATE_LIMITER


@pytest.fixture(autouse=True)
def reset_rate_limiter_for_tests():
    """Ensure rate limits do not bleed across test cases."""
    GLOBAL_RATE_LIMITER.reset()
    yield
    GLOBAL_RATE_LIMITER.reset()


@pytest.fixture(autouse=True)
def isolate_camera_geometry(tmp_path_factory, monkeypatch):
    """Tests must not depend on the calibrated camera_geometry.json shipped for the sample clips."""
    import os

    if "URBANFLOW_CAMERA_GEOMETRY" not in os.environ:
        monkeypatch.setenv("URBANFLOW_CAMERA_GEOMETRY", str(tmp_path_factory.getbasetemp() / "no-camera-geometry.json"))
    yield
