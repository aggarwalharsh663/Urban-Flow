# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

import io
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import sys
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

import security_config
from main import app

client = TestClient(app)
VALID_TOKEN = security_config.get_or_create_api_token()
AUTH_HEADERS = {"X-API-Token": VALID_TOKEN}


def create_real_png_bytes(width=64, height=64) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(50, 100, 150))
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_privacy_status_in_health():
    """Health check explicitly states privacy_mode: local_default and no cloud AI."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data.get("privacy_mode") == "local_default"
    assert data.get("storage") == "local"
    assert "gemini_available" not in data


def test_local_only_mode_never_calls_gemini_by_default(monkeypatch):
    """Even if GEMINI_API_KEY is set in environment, analysis is strictly local YOLOv8."""
    import main as main_module
    monkeypatch.setenv("GEMINI_API_KEY", "test_gemini_key_12345")
    assert not hasattr(main_module, "analyse_with_gemini")

    fake_local_result = {
        "counts": {"North": 5, "South": 5, "East": 5, "West": 5},
        "total_count": 20,
        "detections": [],
        "annotated_filename": "local-annotated.jpg",
        "analysis_provider": "local-yolo",
    }

    with patch("main.analyse_image", return_value=fake_local_result) as mock_local:
        real_png = create_real_png_bytes()
        response = client.post(
            "/api/analyse-image",
            headers=AUTH_HEADERS,
            files={"file": ("junction.png", real_png, "image/png")},
            data={"junction_name": "Local Only Junction"},
        )
        assert response.status_code == 200
        assert mock_local.called
        data = response.json()
        assert data.get("analysis_provider") == "local-yolo"


def test_cloud_opt_in_ignored_in_local_only_build(monkeypatch):
    """Even if a client sends use_cloud_ai=true, local YOLOv8 is always used."""
    monkeypatch.setenv("GEMINI_API_KEY", "test_gemini_key_12345")

    fake_local_result = {
        "counts": {"North": 3, "South": 3, "East": 3, "West": 3},
        "total_count": 12,
        "detections": [],
        "annotated_filename": "local-annotated.jpg",
        "analysis_provider": "local-yolo",
    }

    with patch("main.analyse_image", return_value=fake_local_result) as mock_local:
        real_png = create_real_png_bytes()
        response = client.post(
            "/api/analyse-image",
            headers=AUTH_HEADERS,
            files={"file": ("junction.png", real_png, "image/png")},
            data={"junction_name": "Cloud Ignored Junction", "use_cloud_ai": "true"},
        )
        assert response.status_code == 200
        assert mock_local.called
        data = response.json()
        assert data.get("analysis_provider") == "local-yolo"
