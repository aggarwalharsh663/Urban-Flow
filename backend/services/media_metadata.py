# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Removes private information from the stored copy of an upload (UF-20).

A phone writes the place, the time, the device and often a small second picture into each photo and video.
Urban Flow needs none of it, except how the photo has to be turned: this decides the approach of each vehicle.
Pixels, colour profile and video frames stay as they are, nothing is compressed again.
"""
from __future__ import annotations

import logging
import os
import re
import struct
import zlib
from pathlib import Path
from typing import BinaryIO, Optional

from PIL import Image

try:
    from security_config import InvalidMediaError
except ImportError:  # pragma: no cover - package-relative import when run from repo root
    from backend.security_config import InvalidMediaError

# At debug level the picture library writes every Exif value into the log
logging.getLogger("PIL").setLevel(logging.INFO)

_ORIENTATION = 0x0112
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# The picture itself, its colours and its size. Text, time, Exif and unknown chunks are not in the list.
_PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"cICP", b"sBIT", b"bKGD", b"pHYs"}
_MP4_KEEP = {b"ftyp", b"styp", b"moov", b"mdat", b"moof", b"mfra", b"sidx", b"ssix", b"pdin", b"free", b"skip", b"wide"}
_MP4_PRIVATE = {b"udta", b"meta", b"uuid"}
_AVI_PRIVATE = {b"JUNK", b"IDIT", b"ISMP", b"_PMX", b"strd", b"strn"}
_AVI_PRIVATE_LISTS = {b"INFO", b"exif", b"ncdt"}


def _orientation_only(exif: bytes) -> Optional[bytes]:
    """A new Exif block that says how the photo has to be turned, and nothing else."""
    try:
        tags = Image.Exif()
        tags.load(exif)
        value = tags.get(_ORIENTATION)
    except Exception:  # damaged Exif data is removed like any other
        return None
    if type(value) is not int or not 2 <= value <= 8:  # 1 is a photo that is upright already
        return None
    return b"II*\0" + struct.pack("<IHHHIHHI", 8, 1, _ORIENTATION, 3, 1, value, 0, 0)


def _clean_jpeg(data: bytes) -> bytes:
    damaged = InvalidMediaError("Image validation failed: the picture is damaged.")
    marker_start = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")  # inside the pixels, FF 00 and FF D0-D7 are not markers
    kept, position, has_pixels, has_exif = [b"\xff\xd8"], 2, False, False
    while found := marker_start.search(data, position):
        start, marker = found.start(), data[found.end() - 1]
        if marker == 0xD9:
            break
        if marker in (0x01, 0xD8):
            position = found.end()
            continue
        if start + 4 > len(data):
            raise damaged
        length = struct.unpack_from(">H", data, start + 2)[0]
        end = start + 2 + length
        if length < 2 or end > len(data):
            raise damaged
        body = data[start + 4:end]
        position = end
        if marker == 0xDA:
            pixels_end = marker_start.search(data, end)
            position = pixels_end.start() if pixels_end else len(data)
            kept.append(data[start:position])
            has_pixels = True
        elif marker == 0xE1 and body.startswith(b"Exif\0") and not has_exif:
            orientation = _orientation_only(body)
            if orientation:
                kept.append(b"\xff\xe1" + struct.pack(">H", len(orientation) + 8) + b"Exif\0\0" + orientation)
                has_exif = True
        elif not (0xE0 <= marker <= 0xEF or marker == 0xFE) or (
            (marker == 0xE0 and body.startswith(b"JFIF\0"))
            or (marker == 0xE2 and body.startswith(b"ICC_PROFILE\0"))
            or (marker == 0xEE and body.startswith(b"Adobe"))
        ):
            kept.append(data[start:end])
    if not has_pixels:
        raise damaged
    # Whatever follows the end of the picture is left out: phones put a second picture or a film there
    return b"".join(kept) + b"\xff\xd9"


def _clean_png(data: bytes) -> bytes:
    kept, position = [_PNG_SIGNATURE], len(_PNG_SIGNATURE)
    while position + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, position)
        end = position + 12 + length
        if end > len(data):
            break
        if kind in _PNG_KEEP:
            kept.append(data[position:end])
        elif kind == b"eXIf" and (orientation := _orientation_only(data[position + 8:end - 4])):
            chunk = kind + orientation
            kept.append(struct.pack(">I", len(orientation)) + chunk + struct.pack(">I", zlib.crc32(chunk)))
        if kind == b"IEND":
            return b"".join(kept)
        position = end
    raise InvalidMediaError("Image validation failed: the picture is damaged.")


def _blank(file: BinaryIO, start: int, end: int) -> None:
    file.seek(start)
    for position in range(start, end, 1 << 20):
        file.write(bytes(min(1 << 20, end - position)))


def _clean_mp4(file: BinaryIO, start: int, end: int, inside: bytes = b"") -> None:
    """Private boxes become empty space of the same size, so the places of all video frames stay right."""
    position = start
    while position + 8 <= end:
        file.seek(position)
        header = file.read(16)
        size, kind = struct.unpack_from(">I4s", header)
        body = position + 8
        if size == 1 and len(header) == 16:
            size, body = struct.unpack_from(">Q", header, 8)[0], position + 16
        box_end = end if size == 0 else min(end, position + size)
        if box_end < body:
            raise InvalidMediaError("The video is damaged.")
        if kind in _MP4_PRIVATE or (not inside and kind not in _MP4_KEEP):
            file.seek(position + 4)
            file.write(b"free")
            _blank(file, body, box_end)
        elif kind in (b"free", b"skip", b"wide"):
            _blank(file, body, box_end)
        elif kind in (b"moov", b"moof", b"trak", b"traf"):
            _clean_mp4(file, body, box_end, kind)
        position = box_end


def _clean_avi(file: BinaryIO, start: int, end: int) -> None:
    position = start
    while position + 8 <= end:
        file.seek(position)
        header = file.read(12)
        kind, size = struct.unpack_from("<4sI", header)
        body, chunk_end = position + 8, min(end, position + 8 + size)
        name = header[8:12]
        if kind == b"RIFF":  # its size is wrong in some recordings, so the chunks inside are read one by one
            position += 12
            continue
        if kind in _AVI_PRIVATE or (kind == b"LIST" and name in _AVI_PRIVATE_LISTS):
            file.seek(position)
            file.write(b"JUNK")
            _blank(file, body, chunk_end)
        elif kind == b"LIST" and name in (b"hdrl", b"strl"):
            _clean_avi(file, body + 4, chunk_end)
        position = chunk_end + size % 2


def remove_private_metadata(path: Path, suffix: str) -> None:
    """Clean the app's own copy of an upload in place. Never call this with a file of the user.
    Raises InvalidMediaError if the file is damaged: what cannot be read cannot be cleaned, so it is not stored."""
    with open(path, "r+b") as file:
        if suffix.lower() in (".jpg", ".jpeg", ".png"):
            data = file.read()
            cleaned = _clean_png(data) if data.startswith(_PNG_SIGNATURE) else _clean_jpeg(data)
            file.seek(0)
            file.write(cleaned)
            file.truncate()
        else:
            size = file.seek(0, os.SEEK_END)
            (_clean_avi if suffix.lower() == ".avi" else _clean_mp4)(file, 0, size)
        file.flush()
        os.fsync(file.fileno())
