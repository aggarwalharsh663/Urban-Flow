# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically

"""UF-02: the desktop engine opened any file path it was given. The page side is tested in frontend/test."""

import json
import os
import subprocess
import threading
import sys
import uuid
from pathlib import Path

import cv2
import numpy as np
import pytest

import ipc_worker

BACKEND_DIR = Path(ipc_worker.__file__).resolve().parent
REFUSED = "The file is not an approved upload."


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    """The engine as main() sets it up, with its own upload folder."""
    folder = tmp_path / "uploads"
    folder.mkdir()
    monkeypatch.setattr(ipc_worker, "APPROVED_SOURCE_DIRS", (folder,))
    return folder


def _file(path: Path) -> Path:
    path.write_bytes(b"\xff\xd8\xff\xe0" + bytes(64))
    return path


def test_upload_in_the_approved_folder_is_accepted(uploads):
    picture = _file(uploads / "a.jpg")
    assert ipc_worker.validate_source_path(str(picture)) == picture.resolve()


def test_other_files_are_refused_without_telling_whether_they_exist(uploads, tmp_path):
    existing = _file(tmp_path / "private.jpg")
    (uploads / "sub").mkdir()
    nested = _file(uploads / "sub" / "b.jpg")
    for path in (existing, tmp_path / "missing.jpg", uploads / ".." / "private.jpg", uploads / "missing.jpg", nested, uploads):
        with pytest.raises(PermissionError) as error:
            ipc_worker.validate_source_path(str(path))
        assert str(error.value) == REFUSED


def test_links_out_of_the_folder_are_refused(uploads, tmp_path):
    private = _file(tmp_path / "private.jpg")
    link = uploads / "link.jpg"
    try:
        link.symlink_to(private)
    except OSError:
        pytest.skip("this Windows account may not create file links")
    with pytest.raises(PermissionError):
        ipc_worker.validate_source_path(str(link))


@pytest.mark.skipif(os.name != "nt", reason="junctions exist on Windows only")
def test_junction_out_of_the_folder_is_refused(uploads, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    _file(outside / "private.jpg")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(uploads / "link"), str(outside)], check=True, capture_output=True)
    assert (uploads / "link" / "private.jpg").is_file()
    with pytest.raises(PermissionError):
        ipc_worker.validate_source_path(str(uploads / "link" / "private.jpg"))


def test_running_engine_refuses_private_files(tmp_path):
    """The real process, spoken to like the desktop app does it."""
    private = tmp_path / "private.jpg"
    cv2.imwrite(str(private), np.full((120, 160, 3), 90, np.uint8))
    token = uuid.uuid4().hex
    requests = [
        {"id": "image", "action": "analyse-image", "data": {"file_path": str(private)}},
        {"id": "missing", "action": "analyse-image", "data": {"file_path": str(tmp_path / "missing.jpg")}},
        {"id": "videos", "action": "analyse-multi-video", "data": {"videos": {"north": str(private)}}},
        {"id": "plain", "action": "directions", "data": {}},
    ]
    process = subprocess.Popen(
        [sys.executable, "-B", str(BACKEND_DIR / "ipc_worker.py")],
        cwd=BACKEND_DIR, env={**os.environ, "URBAN_FLOW_IPC_TOKEN": token},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    limit = threading.Timer(90, process.kill)
    limit.start()
    answers = {}
    try:
        process.stdin.write("".join(json.dumps({**r, "token": token}) + "\n" for r in requests))
        process.stdin.flush()  # stay connected: without its app the engine stops all work (UF-13)
        for line in process.stdout:
            answer = json.loads(line)
            answers[answer.get("id")] = answer
            if {r["id"] for r in requests} <= answers.keys():
                break
    finally:
        limit.cancel()
        process.kill()
    for name in ("image", "missing", "videos"):
        assert answers[name]["ok"] is False
        assert answers[name]["error"] == REFUSED
    assert answers["plain"]["ok"] is True
