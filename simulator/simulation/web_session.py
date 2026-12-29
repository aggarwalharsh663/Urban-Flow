# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Sign-in for the simulator page.

A program that can read the shared bridge token (the launcher or the Urban Flow backend) makes a
one-time code. The page exchanges it for a random session token, keeps it for its own tab and sends
it in a header. No cookie is used, so other local servers never receive it.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from typing import Optional

from simulation.bridge_contracts import SIM_LOGIN_SECONDS, read_sim_login_code

IDLE_SECONDS = 60 * 60
MAX_SECONDS = 12 * 3600
MAX_SESSIONS = 50


class SimSessions:
    """Held in memory: every session ends when the simulator stops."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, tuple[float, float, str]] = {}  # hash -> (started, last used, role)
        self._used: dict[str, float] = {}

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()

    def login(self, code: object, bridge_token: str) -> Optional[str]:
        genuine = read_sim_login_code(code, bridge_token)
        if genuine is None:
            return None
        nonce, role = genuine
        now = time.time()
        with self._lock:
            self._used = {n: t for n, t in self._used.items() if now - t < SIM_LOGIN_SECONDS + 60}
            if nonce in self._used:
                return None
            self._used[nonce] = now
            self._sessions = {h: s for h, s in self._sessions.items() if self._alive(s, now)}
            while len(self._sessions) >= MAX_SESSIONS:
                del self._sessions[min(self._sessions, key=lambda h: self._sessions[h][1])]
            token = secrets.token_urlsafe(32)
            self._sessions[self._hash(token)] = (now, now, role)
            return token

    @staticmethod
    def _alive(session: tuple[float, float, str], now: float) -> bool:
        return now - session[0] < MAX_SECONDS and now - session[1] < IDLE_SECONDS

    def role(self, token: object) -> Optional[str]:
        """The role of a valid session, or None."""
        if not isinstance(token, str) or not 32 <= len(token) <= 128:
            return None
        key, now = self._hash(token), time.time()
        with self._lock:
            session = self._sessions.get(key)
            if session is None:
                return None
            if not self._alive(session, now):
                del self._sessions[key]
                return None
            self._sessions[key] = (session[0], now, session[2])
            return session[2]

    def logout(self, token: object) -> None:
        if isinstance(token, str):
            with self._lock:
                self._sessions.pop(self._hash(token), None)
