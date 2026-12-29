# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
"""UF-20: place, time and device never reach the app's folder, and no browser keeps a copy of a private picture."""
import io
import logging
import struct

import cv2
import httpx
import numpy as np
import pytest
from PIL import Image, PngImagePlugin

import ipc_worker
import main
from security_config import InvalidMediaError, generate_media_ticket, validate_image_file, validate_video_file
from services import detection
from services.media_metadata import remove_private_metadata
from tests.test_uf03_video_jobs import CLIP, IMAGE, MULTI, VIDEO, analyser, base_url, folders, idle, limits, post, uploads  # noqa: F401

SECRETS = [b"SecretPhone", b"SecretOwner", b"SecretComment", b"SecretXmp", b"SecretIptc", b"+12.9692+079.1559", b"SECOND-PICTURE"]
SCENE = np.zeros((240, 320, 3), np.uint8)
SCENE[:120, :160], SCENE[:120, 160:], SCENE[120:, :160] = (200, 60, 20), (30, 180, 40), (20, 40, 210)


# ---- files as a phone writes them ------------------------------------------------------------------------------
def exif(orientation=6):
    tags = Image.Exif()
    tags[0x010F], tags[0x013B], tags[0x0112] = "SecretPhone", "SecretOwner", orientation
    tags.get_ifd(0x8825).update({1: "N", 2: (12.0, 58.0, 9.0), 3: "E", 4: (79.0, 9.0, 21.0)})  # GPS
    tags.get_ifd(0x8769)[0x9003] = "2026:12:28 10:00:00"
    return tags.tobytes()


def segment(marker, body):
    return bytes([0xFF, marker]) + struct.pack(">H", len(body) + 2) + body


def phone_jpeg(orientation=6, **options):
    out = io.BytesIO()
    Image.fromarray(SCENE[:, :, ::-1]).save(
        out, "JPEG", quality=92, exif=exif(orientation), comment=b"SecretComment", icc_profile=b"a colour profile", **options)
    data = out.getvalue()
    extra = segment(0xE1, b"http://ns.adobe.com/xap/1.0/\0<x>SecretXmp</x>") + segment(0xED, b"Photoshop 3.0\0SecretIptc")
    return data[:2] + extra + data[2:] + b"SECOND-PICTURE" + data


def phone_png(orientation=6):
    notes = PngImagePlugin.PngInfo()
    notes.add_text("Author", "SecretOwner")
    notes.add_itxt("XML:com.adobe.xmp", "SecretXmp")
    notes.add_text("Comment", "SecretComment", zip=True)
    out = io.BytesIO()
    Image.fromarray(SCENE[:, :, ::-1]).save(out, "PNG", pnginfo=notes, exif=exif(orientation))
    return out.getvalue() + b"SECOND-PICTURE"


def box(kind, body):
    return struct.pack(">I4s", len(body) + 8, kind) + body


def phone_mp4():
    """The place in moov/udta like Android, in moov/meta like Apple, in the track, and in boxes after the film."""
    apple = box(b"hdlr", bytes(8) + b"mdta" + bytes(13)) + \
        box(b"keys", struct.pack(">II", 0, 1) + box(b"mdta", b"com.apple.quicktime.model")) + \
        box(b"ilst", box(struct.pack(">I", 1), box(b"data", struct.pack(">II", 1, 0) + b"SecretPhone")))
    place = box(b"udta", box(b"\xa9xyz", b"\x00\x12\x15\xc7+12.9692+079.1559/")) + box(b"meta", apple)
    at = CLIP.index(b"moov") - 4
    size = struct.unpack_from(">I", CLIP, at)[0]
    moov = CLIP[at + 8:at + size]
    trak = moov.index(b"trak") - 4
    trak_size = struct.unpack_from(">I", moov, trak)[0]
    moov = moov[:trak] + box(b"trak", moov[trak + 8:trak + trak_size] + place) + moov[trak + trak_size:] + place
    return CLIP[:at] + box(b"moov", moov) + CLIP[at + size:] + box(b"uuid", bytes.fromhex("be7acfcb97a942e89c71999491e3afac") + b"SecretXmp") + box(b"sefd", b"SecretOwner")


def phone_avi(tmp_path):
    path = tmp_path / "make.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    for i in range(25):
        writer.write(np.full((240, 320, 3), i * 5, np.uint8))
    writer.release()

    def chunk(kind, body):
        return kind + struct.pack("<I", len(body)) + body + b"\0" * (len(body) % 2)
    data = path.read_bytes() + chunk(b"LIST", b"INFO" + chunk(b"IART", b"SecretOwner")) + chunk(b"JUNK", b"SecretPhone") + \
        chunk(b"_PMX", b"SecretXmp")
    return data[:4] + struct.pack("<I", len(data) - 8) + data[8:]


def clean(tmp_path, data, suffix):
    path = tmp_path / f"copy{suffix}"
    path.write_bytes(data)
    remove_private_metadata(path, suffix)
    return path


def frames(path):
    video, found = cv2.VideoCapture(str(path)), []
    while (shot := video.read())[0]:
        found.append(shot[1])
    video.release()
    return found


def assert_private(data):
    for secret in SECRETS + [b"2026:12:28", b"\xa9xyz"]:
        assert secret not in data, secret


# ---- pictures ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("make, suffix", [(phone_jpeg, ".jpg"), (phone_png, ".png")])
def test_only_the_orientation_is_left(tmp_path, make, suffix, orientation):
    before = tmp_path / f"before{suffix}"
    before.write_bytes(make(orientation))
    assert b"SecretPhone" in before.read_bytes() and Image.open(before).getexif().get_ifd(0x8825), "the test file has no GPS"
    path = clean(tmp_path, before.read_bytes(), suffix)
    assert_private(path.read_bytes())
    with Image.open(path) as picture:
        tags = picture.getexif()
        assert dict(tags) == ({} if orientation == 1 else {0x0112: orientation})
        assert not tags.get_ifd(0x8825) and not tags.get_ifd(0x8769)
    # The detection sees exactly the same pixels, turned in the same way: the approaches do not change
    assert np.array_equal(cv2.imread(str(before)), cv2.imread(str(path)))
    validate_image_file(path)


@pytest.mark.parametrize("options", [{"progressive": True}, {"subsampling": 0}, {"restart_marker_blocks": 4}, {"optimize": True}])
def test_all_kinds_of_jpeg_keep_their_pixels(tmp_path, options):
    before = tmp_path / "before.jpg"
    before.write_bytes(phone_jpeg(**options))
    path = clean(tmp_path, before.read_bytes(), ".jpeg")
    assert np.array_equal(cv2.imread(str(before)), cv2.imread(str(path)))
    assert Image.open(path).info["icc_profile"] == b"a colour profile"
    assert_private(path.read_bytes())


def test_cleaning_twice_changes_nothing(tmp_path):
    for make, suffix in ((phone_jpeg, ".jpg"), (phone_png, ".png")):
        once = clean(tmp_path, make(), suffix).read_bytes()
        assert clean(tmp_path, once, suffix).read_bytes() == once


@pytest.mark.parametrize("damage", [b"", b"\xff\xff\xff\xff", b"II*\0\xff\xff\xff\xff", b"MM\0*\0\0\0\x08\xff\xff" + b"\x01" * 40])
def test_damaged_exif_is_removed_and_the_photo_still_works(tmp_path, damage):
    plain = cv2.imencode(".jpg", SCENE)[1].tobytes()
    path = clean(tmp_path, plain[:2] + segment(0xE1, b"Exif\0\0" + damage) + plain[2:], ".jpg")
    assert b"Exif" not in path.read_bytes() and np.array_equal(cv2.imread(str(path)), cv2.imdecode(np.frombuffer(plain, np.uint8), 1))


def test_a_photo_without_its_last_bytes_still_works(tmp_path):
    plain = cv2.imencode(".jpg", SCENE)[1].tobytes()
    assert clean(tmp_path, plain[:-2], ".jpg").read_bytes() == plain


@pytest.mark.parametrize("data, suffix", [
    (b"\xff\xd8\xff", ".jpg"), (b"\xff\xd8\xff\xe1\xff\xff", ".jpg"), (b"\xff\xd8\xff\xe1\x00\x00abc", ".jpg"),
    (b"\xff\xd8\xff\xd9", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"), (b"\x89PNG\r\n\x1a\n\xff\xff\xff\xffIDAT" + b"x" * 20, ".png"),
    (struct.pack(">I4s", 3, b"moov") + b"x" * 20, ".mp4"),
])
def test_damaged_files_get_a_clear_refusal(tmp_path, data, suffix):
    with pytest.raises(InvalidMediaError, match="damaged"):
        clean(tmp_path, data, suffix)


def test_random_damage_never_causes_another_error(tmp_path):
    rng = np.random.default_rng(20)
    for data, suffix in ((phone_jpeg(), ".jpg"), (phone_png(), ".png"), (phone_mp4(), ".mp4"), (phone_avi(tmp_path), ".avi")):
        for _ in range(60):
            broken = bytearray(data[:int(rng.integers(12, len(data)))])
            for place in rng.integers(0, len(broken), 6):
                broken[place] = int(rng.integers(0, 256))
            try:
                clean(tmp_path, bytes(broken), suffix)
            except InvalidMediaError:
                pass


# ---- videos --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("suffix", [".mp4", ".avi"])
def test_a_video_loses_its_place_but_no_frame(tmp_path, suffix):
    data = phone_mp4() if suffix == ".mp4" else phone_avi(tmp_path)
    before = tmp_path / f"before{suffix}"
    before.write_bytes(data)
    assert b"Secret" in data
    path = clean(tmp_path, data, suffix)
    assert_private(path.read_bytes())
    assert path.stat().st_size == len(data), "the places of the frames would be wrong"
    old, new = frames(before), frames(path)
    assert len(old) == len(new) == 25 and all(map(np.array_equal, old, new))
    assert validate_video_file(path) == validate_video_file(before)


def test_a_video_that_is_turned_stays_turned(tmp_path):
    """The rotation is in the track itself, not in the private boxes."""
    matrix = struct.pack(">9i", 0, 1 << 16, 0, -(1 << 16), 0, 0, 0, 0, 1 << 30)
    data = bytearray(phone_mp4())
    at = data.index(b"tkhd") + 4 + 40
    data[at:at + 36] = matrix
    before = tmp_path / "before.mp4"
    before.write_bytes(bytes(data))
    path = clean(tmp_path, bytes(data), ".mp4")
    assert frames(before)[0].shape == frames(path)[0].shape == (320, 240, 3)


def test_boxes_with_long_and_open_sizes(tmp_path):
    long = struct.pack(">I4sQ", 1, b"udta", 16 + 11) + b"SecretOwner"
    data = box(b"ftyp", b"isom") + box(b"moov", long) + struct.pack(">I4s", 0, b"uuid") + b"SecretXmp"
    cleaned = clean(tmp_path, data, ".mp4").read_bytes()
    assert len(cleaned) == len(data) and b"Secret" not in cleaned


# ---- the running server ----------------------------------------------------------------------------------------------
def files_for(path):
    if path == MULTI:
        return {"north_file": ("n.mp4", phone_mp4()), "east_file": ("e.mp4", CLIP)}
    return {"file": ("road.jpg", phone_jpeg()) if path == IMAGE else ("road.mp4", phone_mp4())}


@pytest.mark.parametrize("path", [IMAGE, VIDEO, MULTI])
def test_nothing_private_in_folder_answer_report_or_log(post, limits, analyser, caplog, path):
    runner, _ = limits(), analyser()
    with caplog.at_level(logging.DEBUG):
        response = post(path, files_for(path))
    assert response.status_code == 200 and idle(runner)
    stored = [p for folder in (main.UPLOAD_DIR, main.REPORT_DIR) for p in folder.iterdir()]
    assert len(stored) >= 3
    for file in stored:
        assert_private(file.read_bytes())
    assert_private(response.content)
    assert_private(caplog.text.encode())


def test_the_original_that_is_served_has_no_place(post, limits, analyser, base_url):
    limits(), analyser()
    url = post(IMAGE, files_for(IMAGE)).json()["original_url"]
    answer = httpx.get(base_url + url, headers=post.headers)
    assert answer.status_code == 200 and answer.headers["cache-control"] == "private, no-store"
    assert_private(answer.content)
    assert httpx.get(base_url + url, headers={"Host": "127.0.0.1:8000"}).status_code == 401
    name = url.rsplit("/", 1)[1]
    ticket = httpx.get(base_url + url, headers={"Host": "127.0.0.1:8000"}, params={"ticket": generate_media_ticket(name)})
    assert ticket.status_code == 200 and ticket.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("name", ["../reports/x.json", "..%2f..%2f.env", "%2e%2e%2f.analysis_cache%2f" + "a" * 40 + ".jpg", ".analysis_cache/" + "a" * 40 + ".jpg"])
def test_the_result_cache_cannot_be_read_over_the_network(base_url, post, name):
    answer = httpx.get(f"{base_url}/uploads/{name}", headers=post.headers)
    assert answer.status_code in (400, 404) or "text/html" in answer.headers["content-type"]


def test_a_damaged_photo_leaves_nothing_behind(post, limits, analyser):
    runner, fake = limits(), analyser()
    end = phone_png().index(b"IEND") - 4
    response = post(IMAGE, {"file": ("road.png", phone_png()[:end])})
    assert response.status_code == 400 and idle(runner) and fake.calls == 0 and uploads() == []


# ---- the desktop app ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name, make", [("street.JPG", phone_jpeg), ("street.png", phone_png), ("street.mp4", phone_mp4)])
def test_the_desktop_copy_is_clean_and_the_original_untouched(tmp_path, monkeypatch, name, make):
    monkeypatch.setattr(ipc_worker, "UPLOAD_DIR", tmp_path / "uploads")
    source = tmp_path / name
    source.write_bytes(make())
    copy, _ = ipc_worker.safe_copy_to_upload_dir(source)
    assert_private(copy.read_bytes())
    assert source.read_bytes() == make()
    assert list((tmp_path / "uploads").iterdir()) == [copy]


def test_a_turned_photo_gives_the_same_approach(tmp_path, monkeypatch):
    """A phone photo that was held upright: without its orientation the vehicles would be on other roads."""
    seen = []
    monkeypatch.setattr(detection, "_get_model", lambda: None)
    monkeypatch.setattr(detection, "_detect_candidates", lambda frame, **k: (seen.append(frame), ([], 0, False))[1])
    before = tmp_path / "before.jpg"
    before.write_bytes(phone_jpeg(6))
    detection.analyse_image(before, tmp_path)
    detection.analyse_image(clean(tmp_path, before.read_bytes(), ".jpg"), tmp_path)
    assert seen[0].shape == (320, 240, 3) and np.array_equal(*seen)
    assert_private((tmp_path / "copy-annotated.jpg").read_bytes())
