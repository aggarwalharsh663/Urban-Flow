# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-12: temporary and intermediate files. The server, the uploads, the folders and the second program are real."""
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

import ipc_worker
import main
import security_config
from security_config import GLOBAL_STORAGE_MANAGER, cleanup_storage
from services import video_tracker
from tests.test_uf03_video_jobs import CLIP, IMAGE, MULTI, PICTURE, VIDEO, analyser, base_url, folders, idle, limits, post, until, uploads  # noqa: F401

BACKEND = Path(main.__file__).parent


def make(path, size=1000, age=0.0):
    path.write_bytes(b"x" * size)
    os.utime(path, (time.time() - age,) * 2)
    return path


def link(path, target):
    """A link to a file, or a junction to a folder on Windows. Junctions need no special rights."""
    if target.is_dir() and os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(path), str(target)], check=True, capture_output=True)
        return
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("this account may not create symbolic links")


def everything(folder):
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


# ---- creation --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", [
    "road.mp4", "../../evil.mp4", r"..\..\evil.mp4", r"C:\Windows\evil.mp4", "/etc/evil.mp4", "a\x00b.mp4", "CON.mp4",
    "x" * 300 + ".mp4", "road.exe.mp4", "road.mp4:stream.mp4", "\u202e4pm.mp4",
])
def test_the_name_of_the_user_never_becomes_a_path(post, limits, analyser, tmp_path, name):
    runner, _ = limits(), analyser()
    response = post(VIDEO, {"file": (name, CLIP)})
    assert idle(runner)
    assert response.status_code in (200, 400, 422)
    names = everything(tmp_path)
    assert all(re.fullmatch(r"uploads/[0-9a-f]{32}(\.mp4|-annotated\.jpg)|reports/[0-9a-f]+\.json", n) for n in names), names


def test_uploads_at_the_same_time_have_their_own_files(post, limits, analyser):
    runner, fake = limits(max_jobs=4, max_queued=4, queue_wait=60), analyser()
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(post(VIDEO).json())) for _ in range(6)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert idle(runner) and fake.calls == 6
    assert len({a["original_url"] for a in answers}) == len({a["annotated_url"] for a in answers}) == 6
    assert len(uploads()) == 12 and not [n for n in uploads() if n.startswith((".tmp_", "staging_"))]


def test_a_file_or_link_that_is_already_there_is_never_written(post, limits, analyser, tmp_path, monkeypatch):
    outside = make(tmp_path / "outside.txt")

    class Known:
        hex = "a" * 32

    monkeypatch.setattr(main.uuid, "uuid4", lambda: Known)
    runner, _ = limits(), analyser()
    os.link(outside, main.UPLOAD_DIR / f".tmp_{Known.hex}.mp4")  # a hard link needs no special rights
    assert post(VIDEO, {"file": ("a.mp4", CLIP)}).status_code == 500
    assert idle(runner) and outside.read_bytes() == b"x" * 1000


def test_new_files_belong_to_the_user_only(tmp_path):
    folder = tmp_path / "private"
    folder.mkdir()
    security_config.secure_file_permissions(folder)
    file = make(folder / "a.mp4")
    if os.name == "nt":
        listed = subprocess.run(["icacls", str(file)], capture_output=True, text=True).stdout
        assert listed.count(":(") == 1 and os.environ["USERNAME"].lower() in listed.lower()
    else:
        assert folder.stat().st_mode & 0o077 == 0
    source = (BACKEND / "main.py").read_text(encoding="utf-8")
    assert "secure_file_permissions(UPLOAD_DIR)" in source


def test_the_result_cache_is_written_in_one_step(tmp_path, monkeypatch):
    target = tmp_path / ("a" * 40 + ".json")
    errors = []

    def write(i):
        try:
            video_tracker._write_in_one_step(target, bytes([65 + i]) * 200_000)
        except PermissionError:
            pass  # Windows: replaced by another job at the same moment. The cache skips the entry then.
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(i,)) for i in range(8)]
    [t.start() for t in threads], [t.join() for t in threads]
    data = target.read_bytes()
    assert not errors and len(data) == 200_000 and len(set(data)) == 1  # never a mixture of two jobs
    assert everything(tmp_path) == {target.name}


# ---- reading ---------------------------------------------------------------------------------------------------
def test_unfinished_and_foreign_files_cannot_be_read(base_url, post, tmp_path):
    make(main.UPLOAD_DIR / ".tmp_abc.mp4"), make(main.UPLOAD_DIR / "staging_abc.tmp"), make(main.UPLOAD_DIR / "ok.mp4")
    make(main.REPORT_DIR / "tmp_abc_1.json"), make(tmp_path / "secret.mp4")
    for name in (".tmp_abc.mp4", "staging_abc.tmp", "..%2Fsecret.mp4", "..%5Csecret.mp4", "ok.mp4::$DATA", "ok.mp4."):
        assert httpx.get(f"{base_url}/uploads/{name}", headers=post.headers).status_code in (403, 404), name
    assert httpx.get(base_url + "/api/reports/tmp_abc_1", headers=post.headers).status_code == 400
    assert httpx.get(base_url + "/uploads/ok.mp4", headers={"Host": "127.0.0.1:8000"}).status_code == 401
    assert httpx.get(base_url + "/uploads/ok.mp4", headers=post.headers).status_code == 200


def test_a_link_in_the_upload_folder_cannot_be_read(base_url, post, tmp_path):
    link(main.UPLOAD_DIR / "linked.mp4", make(tmp_path / "secret.mp4"))
    assert httpx.get(base_url + "/uploads/linked.mp4", headers=post.headers).status_code == 403


def test_answers_do_not_name_the_storage_place(base_url, post, limits, analyser, tmp_path):
    limits(), analyser()
    texts = [post(VIDEO).text, httpx.get(base_url + "/api/health", headers=post.headers).text]
    analyser(error=OSError(13, "Permission denied", str(tmp_path / "uploads" / "x.mp4")))
    texts.append(post(VIDEO).text)
    for text in texts:
        assert tmp_path.name not in text and "Temp" not in text and ":\\" not in text


# ---- cleanup ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", [IMAGE, VIDEO, MULTI])
def test_a_failed_job_leaves_nothing(post, limits, analyser, tmp_path, path):
    runner = limits()
    analyser(error=RuntimeError("x"))
    assert post(path, {"file": ("a.jpg", PICTURE)} if path == IMAGE else None).status_code == 500
    assert idle(runner) and everything(tmp_path) == set()
    assert GLOBAL_STORAGE_MANAGER._held == {} and GLOBAL_STORAGE_MANAGER._reservations == {}


def test_an_interrupted_run_is_cleaned_up(tmp_path):
    old = security_config.PARTIAL_FILE_SECONDS + 60
    left = [make(main.UPLOAD_DIR / ".tmp_abc.mp4", age=old), make(main.UPLOAD_DIR / "staging_abc.tmp", age=old),
            make(main.REPORT_DIR / "tmp_abc_1.json", age=old)]
    kept = [make(main.UPLOAD_DIR / ".tmp_new.mp4"), make(main.UPLOAD_DIR / "abc.mp4", age=old), make(main.REPORT_DIR / "abc.json", age=old)]
    cleanup_storage(main.UPLOAD_DIR, main.REPORT_DIR)
    assert not any(p.exists() for p in left) and all(p.exists() for p in kept)


def test_a_running_job_keeps_its_video_and_its_picture():
    video, picture = make(main.UPLOAD_DIR / "a1.mp4", age=100), make(main.UPLOAD_DIR / "a1-north-annotated.jpg", age=100)
    other = make(main.UPLOAD_DIR / "b2.mp4")
    cleanup_storage(main.UPLOAD_DIR, main.REPORT_DIR, active_files={str(video.resolve())}, max_bytes=1)
    assert video.exists() and picture.exists() and not other.exists()


CLEAN = ("import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; import security_config as s;"
         "s.cleanup_storage(Path(sys.argv[2]), Path(sys.argv[3]), max_bytes=1)")


def test_a_second_program_does_not_delete_the_files_of_a_running_job(post, limits, analyser):
    runner, fake = limits(), analyser(seconds=60)
    answers = []
    first = threading.Thread(target=lambda: answers.append(post(MULTI)))
    first.start()
    assert until(lambda: fake.running and len(uploads()) == 3)
    idle_file = make(main.UPLOAD_DIR / "c3.mp4")
    before = set(uploads()) - {idle_file.name}
    subprocess.run([sys.executable, "-B", "-c", CLEAN, str(BACKEND), str(main.UPLOAD_DIR), str(main.REPORT_DIR)], check=True, timeout=60)
    assert set(uploads()) == before
    fake.seconds = 0
    first.join()
    assert answers[0].status_code == 200 and idle(runner) and GLOBAL_STORAGE_MANAGER._held == {}
    subprocess.run([sys.executable, "-B", "-c", CLEAN, str(BACKEND), str(main.UPLOAD_DIR), str(main.REPORT_DIR)], check=True, timeout=60)
    assert uploads() == []  # nothing is protected longer than its job


def test_the_desktop_worker_holds_and_frees_its_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(ipc_worker, "UPLOAD_DIR", main.UPLOAD_DIR)
    monkeypatch.setattr(ipc_worker, "REPORT_DIR", main.REPORT_DIR)
    held = []

    def fail(path, *args, **kwargs):
        held.append(security_config._is_held(path))
        raise RuntimeError("x")

    monkeypatch.setattr(ipc_worker, "analyse_video", fail)
    source = tmp_path / "clip.mp4"
    source.write_bytes(CLIP)
    with pytest.raises(RuntimeError):
        ipc_worker.handle_analyse({"file_path": str(source)}, video=True)
    assert held == [True] and uploads() == [] and source.read_bytes() == CLIP and GLOBAL_STORAGE_MANAGER._held == {}


def test_cleanup_never_leaves_its_folders(tmp_path, monkeypatch):
    documents = tmp_path / "documents"
    documents.mkdir()
    old = 30 * 86400
    kept = [make(documents / n, age=old) for n in ("thesis.docx", ".tmp_x.mp4", "tmp_x.json", "x.json", "a" * 40 + ".jpg")]
    linked = tmp_path / "linked"
    link(linked, documents)
    monkeypatch.setenv("URBANFLOW_RESULT_CACHE_DIR", str(linked))
    cleanup_storage(linked, linked, max_bytes=1)
    assert all(p.exists() for p in kept)


def test_cleanup_deletes_a_link_but_not_its_target(tmp_path):
    outside = make(tmp_path / "outside.mp4", age=30 * 86400)
    link(main.UPLOAD_DIR / "old.mp4", outside)
    cleanup_storage(main.UPLOAD_DIR, main.REPORT_DIR)
    assert outside.exists() and uploads() == []


# ---- storage ---------------------------------------------------------------------------------------------------
def test_full_storage_is_a_clear_error_and_leaves_nothing(post, limits, analyser, monkeypatch):
    runner, _ = limits(), analyser()
    monkeypatch.setattr(GLOBAL_STORAGE_MANAGER, "max_bytes", 1000)
    answer = post(VIDEO)
    assert answer.status_code == 507 and "Storage quota exceeded" in answer.json()["error"]
    assert idle(runner) and uploads() == [] and GLOBAL_STORAGE_MANAGER._reservations == {}
