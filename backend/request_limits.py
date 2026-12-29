# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Limits for the body of every request (UF-11).

FastAPI receives a whole body, and stores uploads in the temporary folder, BEFORE it runs the checks of an endpoint.
Without a limit in front of that, anybody could fill the memory or the disk, even without signing in. LimitedRoute is
the class of all routes, so a new endpoint cannot forget the limits:
- an upload is admitted first: sign-in, right, rate limit, a free place and free disk space,
- every body has a maximum size, checked against Content-Length and again while it arrives, and a maximum time.
"""
from __future__ import annotations

import asyncio
import errno
import time
from contextlib import nullcontext
from typing import Callable, ContextManager

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute

MAX_JSON_BYTES = 256 * 1024  # the largest normal message, 64 campus junctions, has about 60 KB
JSON_SECONDS = 30
UPLOAD_SECONDS = 600  # as long as the web page waits
IDLE_SECONDS = 30  # longest pause inside a body
FORM_OVERHEAD = 1024 * 1024  # text fields and separators of an upload form
_DISCARD_SECONDS = 3


def is_disk_full(exc: BaseException | None) -> bool:
    """True if this error, or the one that caused it, says that the disk is full."""
    while exc is not None:
        if isinstance(exc, OSError) and (exc.errno in (errno.ENOSPC, errno.EDQUOT) or getattr(exc, "winerror", 0) in (39, 112)):
            return True
        exc = exc.__cause__
    return False


def disk_full_error() -> HTTPException:
    return HTTPException(507, "There is not enough free disk space for this upload. Free some space and try again.")


def _size_text(size: int) -> str:
    return f"{size // (1024 * 1024)} MB" if size >= 1024 * 1024 else f"{size // 1024} KB"


class _Body:
    """The `receive` function of a request, with a limit for size and time."""

    def __init__(self, receive: Callable, limit: int, seconds: float, overhead: int = 0):
        self._receive, self._limit, self._overhead = receive, limit, overhead
        self._deadline = time.monotonic() + seconds
        self._size = 0
        self.complete = False

    def too_large(self) -> HTTPException:
        return HTTPException(413, f"The request exceeds the {_size_text(self._limit - self._overhead)} limit.")

    async def __call__(self) -> dict:
        if self.complete:  # what follows is only the news that the client has gone
            return await self._receive()
        try:
            wait = min(IDLE_SECONDS, self._deadline - time.monotonic())
            message = await asyncio.wait_for(self._receive(), max(0.0, wait))
        except asyncio.TimeoutError:
            raise HTTPException(408, "The request took too long to arrive.") from None
        self.complete = message["type"] != "http.request" or not message.get("more_body", False)
        self._size += len(message.get("body", b""))
        if self._size > self._limit:
            raise self.too_large()
        return message

    async def discard(self) -> None:
        """Throw away the rest for a moment. If the connection is closed at once, the client loses the answer."""
        end = time.monotonic() + _DISCARD_SECONDS
        while not self.complete and (left := end - time.monotonic()) > 0:
            try:
                message = await asyncio.wait_for(self._receive(), left)
            except asyncio.TimeoutError:
                return
            self.complete = message["type"] != "http.request" or not message.get("more_body", False)


def declared_size(request: Request) -> int | None:
    """Content-Length, or None if the client did not send it (chunked)."""
    value = request.headers.get("content-length")
    if value is None:
        return None
    if not (value.isascii() and value.isdigit()):
        raise HTTPException(400, "Invalid Content-Length.")
    return int(value)


def limited_route(uploads: dict[str, Callable[[], int]], admit: Callable[[Request, int], ContextManager]) -> type[APIRoute]:
    """
    The route class. `uploads` gives the maximum size of a form for each upload address. `admit(request, size)` checks
    the caller and reserves a place until the request has ended. It raises an HTTP error to refuse the upload.
    """

    class LimitedRoute(APIRoute):
        def get_route_handler(self) -> Callable:
            handler = super().get_route_handler()

            async def limited(request: Request):
                if request.method in ("GET", "HEAD"):
                    return await handler(request)
                upload = uploads.get(self.path)
                limit = upload() if upload else MAX_JSON_BYTES
                if upload:
                    body = _Body(request.receive, limit, UPLOAD_SECONDS, FORM_OVERHEAD)
                else:
                    body = _Body(request.receive, limit, JSON_SECONDS)
                try:
                    size = declared_size(request)
                    body.complete = size == 0
                    # Who is asking comes first, so a stranger does not learn the limits
                    with admit(request, limit if size is None else min(size, limit)) if upload else nullcontext():
                        if size is not None and size > limit:
                            raise body.too_large()
                        return await handler(Request(request.scope, body, request._send))
                except Exception as exc:
                    await body.discard()
                    if is_disk_full(exc):
                        raise disk_full_error() from exc
                    raise

            return limited

    return LimitedRoute
