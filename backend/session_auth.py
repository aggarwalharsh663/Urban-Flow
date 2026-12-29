# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Browser sessions for Urban Flow (UF-01).

The master API token never leaves the server side. A browser gets access like this:

  1. A launcher running as the same Windows user reads the protected master token and derives a
     launch code from it: signed, valid for two minutes, usable once.
  2. The page posts that code to /api/session/login and receives an opaque random session id in an
     HttpOnly, Secure, SameSite=Strict cookie.
  3. The answer also contains a second secret, the proof. The page keeps it in its own storage and sends it
     in the X-UF-Session header. Cookies go to every port of this computer, page storage does not, so another
     local server that receives the cookie can do nothing with it.
  4. Only SHA-256 hashes of both are stored, together with the scopes and expiry times.

A session ends when it is idle for too long, reaches its maximum age, is revoked, or when the master
token is replaced. Its id is replaced regularly while it is in use. Any storage error denies access.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import logging
import os
import secrets
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import security_config
from security_config import (
    SCOPE_INFERENCE_WRITE,
    SCOPE_READ,
    SCOPE_REPORTS_WRITE,
    resolve_data_dir,
    safe_equals,
    secure_file_permissions,
)

logger = logging.getLogger("urban_flow.session")

SESSION_COOKIE = "uf_session"
PROOF_HEADER = "x-uf-session"
# Earlier versions stored the master token in this cookie. It is never accepted, only deleted.
LEGACY_TOKEN_COOKIE = "urban_flow_token"

# What a signed-in browser may do. The admin scope is reserved for the master token.
SESSION_SCOPES = frozenset({SCOPE_READ, SCOPE_REPORTS_WRITE, SCOPE_INFERENCE_WRITE})


def _env_seconds(name: str, default: int, low: int, high: int) -> int:
    try:
        return min(high, max(low, int(os.getenv(name, "") or default)))
    except ValueError:
        logger.warning("Ignoring invalid %s", name)
        return default


SESSION_IDLE_SECONDS = _env_seconds("URBAN_FLOW_SESSION_IDLE_SECONDS", 60 * 60, 60, 24 * 3600)
SESSION_MAX_SECONDS = _env_seconds("URBAN_FLOW_SESSION_MAX_SECONDS", 12 * 3600, 300, 7 * 24 * 3600)
SESSION_ROTATE_SECONDS = _env_seconds("URBAN_FLOW_SESSION_ROTATE_SECONDS", 15 * 60, 30, 24 * 3600)
# Requests already on their way with the old id still work for this long after a rotation.
ROTATION_GRACE_SECONDS = 30
LAST_SEEN_WRITE_SECONDS = 30
LAUNCH_CODE_SECONDS = 120
MAX_ACTIVE_SESSIONS = 50


def _now() -> float:
    return time.time()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


def _derived_key(purpose: str) -> bytes:
    master = security_config.get_or_create_api_token().strip().encode("utf-8")
    return hmac.new(master, purpose.encode("ascii"), hashlib.sha256).digest()


def _master_fingerprint() -> str:
    """Ties sessions to the current master token without storing anything usable about it."""
    return _derived_key("urban-flow/session-binding/v1").hex()


# --- One-time launch codes -------------------------------------------------

def _launch_signature(expiry: int, nonce: str) -> str:
    mac = hmac.new(_derived_key("urban-flow/launch-code/v1"), f"{expiry}.{nonce}".encode("ascii"), hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()).rstrip(b"=").decode("ascii")


def create_launch_code() -> str:
    """Only code that can already read the master token (same Windows user) can create one."""
    expiry, nonce = int(_now()) + LAUNCH_CODE_SECONDS, secrets.token_urlsafe(24)
    return f"uflc1.{expiry}.{nonce}.{_launch_signature(expiry, nonce)}"


def _read_launch_code(code: object) -> Optional[tuple[int, str]]:
    """Return (expiry, nonce) of a genuine, unexpired code."""
    if not isinstance(code, str) or len(code) > 256 or not code.isascii():
        return None
    parts = code.strip().split(".")
    if len(parts) != 4 or parts[0] != "uflc1" or not parts[1].isdigit() or len(parts[1]) > 12:
        return None
    expiry, nonce = int(parts[1]), parts[2]
    if not safe_equals(parts[3], _launch_signature(expiry, nonce)):
        return None
    left = expiry - _now()
    return (expiry, nonce) if 0 < left <= LAUNCH_CODE_SECONDS + 5 else None


# --- Session storage -------------------------------------------------------

@dataclass(frozen=True)
class Session:
    id_hash: str
    family: str
    scopes: frozenset[str]
    started_at: float
    issued_at: float
    expires_at: float  # maximum age, shared by every id of the same sign-in
    proof_hash: str  # also shared by every id of the same sign-in
    rotated: bool

    @property
    def needs_rotation(self) -> bool:
        return not self.rotated and _now() - self.issued_at >= SESSION_ROTATE_SECONDS


class SessionStore:
    """SQLite-backed, so every worker process sees a revocation immediately."""

    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            base = resolve_data_dir()
            db_path = (base if base.name == "data" else base / "data") / "sessions.sqlite3"
        self.db_path = Path(db_path)
        self._ready = False
        self._lock = threading.Lock()

    @contextlib.contextmanager
    def _db(self):
        self._prepare()
        with contextlib.closing(sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)) as db:
            yield db

    @contextlib.contextmanager
    def _write(self):
        """One writer at a time across all processes; everything or nothing is stored."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def _prepare(self) -> None:
        if self._ready and self.db_path.is_file():
            return
        with self._lock:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.closing(sqlite3.connect(str(self.db_path), timeout=5.0)) as db, db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS browser_sessions (id_hash TEXT PRIMARY KEY, family TEXT NOT NULL,"
                    " scopes TEXT NOT NULL, binding TEXT NOT NULL, started_at REAL NOT NULL, issued_at REAL NOT NULL,"
                    " last_seen REAL NOT NULL, expires_at REAL NOT NULL, proof_hash TEXT NOT NULL, rotated_at REAL, revoked_at REAL)"
                )
                db.execute("CREATE INDEX IF NOT EXISTS idx_browser_sessions_family ON browser_sessions(family)")
                db.execute("CREATE TABLE IF NOT EXISTS used_codes (nonce_hash TEXT PRIMARY KEY, expires_at REAL NOT NULL)")
            for suffix in ("", "-wal", "-shm"):
                path = self.db_path.with_name(self.db_path.name + suffix)
                if path.is_file():
                    secure_file_permissions(path)
            self._ready = True

    @staticmethod
    def _insert(db: sqlite3.Connection, family: str, scopes: Iterable[str], started: float, expires: float, proof_hash: str) -> str:
        session_id, now = secrets.token_urlsafe(32), _now()
        db.execute(
            "INSERT INTO browser_sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
            (_hash(session_id), family, " ".join(sorted(scopes)), _master_fingerprint(), started, now, now, expires, proof_hash),
        )
        return session_id

    def create(self, scopes: Iterable[str] = SESSION_SCOPES, launch_code: Optional[str] = None) -> Optional[tuple[str, str]]:
        """Start a session and return (id, proof). With a launch code, redeeming it is part of the same step."""
        now = _now()
        with self._write() as db:
            if launch_code is not None:
                genuine = _read_launch_code(launch_code)
                if genuine is None:
                    return None
                db.execute("DELETE FROM used_codes WHERE expires_at < ?", (now - 60,))
                used = db.execute("INSERT OR IGNORE INTO used_codes VALUES (?, ?)", (_hash(genuine[1]), genuine[0]))
                if used.rowcount != 1:
                    return None
            db.execute(
                "DELETE FROM browser_sessions WHERE expires_at < ? OR last_seen < ? OR revoked_at < ?",
                (now, now - SESSION_IDLE_SECONDS, now - 3600),
            )
            # Oldest sign-ins make room, so the table cannot grow without limit.
            db.execute(
                "UPDATE browser_sessions SET revoked_at = ? WHERE revoked_at IS NULL AND family NOT IN (SELECT family FROM browser_sessions"
                " WHERE revoked_at IS NULL GROUP BY family ORDER BY MAX(last_seen) DESC LIMIT ?)",
                (now, MAX_ACTIVE_SESSIONS - 1),
            )
            proof = secrets.token_urlsafe(32)
            return self._insert(db, secrets.token_hex(16), scopes, now, now + SESSION_MAX_SECONDS, _hash(proof)), proof

    def get(self, session_id: Optional[str], proof: Optional[str]) -> Optional[Session]:
        """The valid session for this id and proof, or None if it is unknown, expired, revoked or replaced."""
        session = self.find(session_id, proof)
        if session is None or not isinstance(proof, str) or not safe_equals(_hash(proof), session.proof_hash):
            return None
        return session

    def find(self, session_id: Optional[str], proof: Optional[str] = None) -> Optional[Session]:
        """Like get, but it does not refuse a missing or wrong proof. Never use this to grant access."""
        if not isinstance(session_id, str) or not 32 <= len(session_id) <= 128:
            return None
        now, id_hash = _now(), _hash(session_id)
        try:
            with self._db() as db:
                row = db.execute(
                    "SELECT family, scopes, binding, started_at, issued_at, last_seen, expires_at, proof_hash, rotated_at, revoked_at"
                    " FROM browser_sessions WHERE id_hash = ?",
                    (id_hash,),
                ).fetchone()
                if row is None:
                    return None
                family, scopes, binding, started, issued, last_seen, expires, proof_hash, rotated, revoked = row
                if (
                    revoked is not None
                    or now >= expires
                    or now - last_seen >= SESSION_IDLE_SECONDS
                    or (rotated is not None and now - rotated >= ROTATION_GRACE_SECONDS)
                    or not safe_equals(binding, _master_fingerprint())
                ):
                    return None
                # Without the proof it may be a request of another page, which must not keep the session alive (UF-10)
                proven = isinstance(proof, str) and safe_equals(_hash(proof), proof_hash)
                if proven and now - last_seen >= LAST_SEEN_WRITE_SECONDS:
                    db.execute("UPDATE browser_sessions SET last_seen = ? WHERE id_hash = ? AND revoked_at IS NULL", (now, id_hash))
        except sqlite3.Error as exc:
            logger.error("Session storage is unavailable, access denied: %s", exc)
            return None
        return Session(id_hash, family, frozenset(scopes.split()), started, issued, expires, proof_hash, rotated is not None)

    def rotate(self, session: Session) -> Optional[str]:
        """Issue a new id for the same sign-in. Only one of several parallel requests wins."""
        try:
            with self._write() as db:
                changed = db.execute(
                    "UPDATE browser_sessions SET rotated_at = ? WHERE id_hash = ? AND rotated_at IS NULL AND revoked_at IS NULL",
                    (_now(), session.id_hash),
                )
                if changed.rowcount != 1:
                    return None
                return self._insert(db, session.family, session.scopes, session.started_at, session.expires_at, session.proof_hash)
        except sqlite3.Error as exc:
            logger.warning("Session id was not rotated: %s", exc)
            return None

    def revoke(self, session: Session) -> None:
        """Sign out: ends every id that belongs to this sign-in."""
        with self._write() as db:
            db.execute("UPDATE browser_sessions SET revoked_at = ? WHERE family = ? AND revoked_at IS NULL", (_now(), session.family))

    def revoke_all(self) -> int:
        with self._write() as db:
            count = db.execute("SELECT COUNT(DISTINCT family) FROM browser_sessions WHERE revoked_at IS NULL").fetchone()[0]
            db.execute("UPDATE browser_sessions SET revoked_at = ? WHERE revoked_at IS NULL", (_now(),))
            return count


SESSIONS = SessionStore()


# --- Cookies ---------------------------------------------------------------

def cookie_is_secure() -> bool:
    """
    Secure by default. Chrome, Edge and Firefox accept Secure cookies from http://127.0.0.1 because it never
    leaves the computer. URBAN_FLOW_INSECURE_COOKIES=1 exists only for browsers that do not (older Safari).
    """
    return os.getenv("URBAN_FLOW_INSECURE_COOKIES", "").strip() != "1"


SESSION_COOKIE_PATH = "/api"  # uploads, scripts and pictures never receive the session id (FM-2)


def set_session_cookie(response, session_id: str, expires_at: float) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        max_age=max(1, int(expires_at - _now())),
        path=SESSION_COOKIE_PATH,
        httponly=True,
        secure=cookie_is_secure(),
        samesite="strict",
    )
    _delete_cookie(response, SESSION_COOKIE, "/")  # from earlier versions; it would also go to every address


def clear_cookie(response, name: str) -> None:
    if name == SESSION_COOKIE:
        _delete_cookie(response, name, SESSION_COOKIE_PATH)
    _delete_cookie(response, name, "/")


def _delete_cookie(response, name: str, path: str) -> None:
    response.delete_cookie(key=name, path=path, httponly=True, secure=cookie_is_secure(), samesite="strict")


# --- Launcher helpers and command line -------------------------------------

def login_url(base: str = "http://127.0.0.1:8000", section: str = "") -> str:
    """
    Address that signs one browser in. The code sits behind '#', which browsers never send to a server,
    so it cannot appear in access logs or Referer headers. The page removes it from the address bar.
    """
    return f"{base.rstrip('/')}/#login={create_launch_code()}" + (f"&section={section}" if section else "")


def _main(argv: Optional[list[str]] = None) -> int:
    import argparse
    import urllib.request
    import webbrowser

    parser = argparse.ArgumentParser(description="Sign in to Urban Flow, or end access.")
    commands = parser.add_subparsers(dest="command", required=True)
    opener = commands.add_parser("open", help="open the app in the browser, signed in")
    opener.add_argument("--wait", type=int, default=0, help="seconds to wait until the app answers")
    link = commands.add_parser("link", help="print a one-time sign-in address")
    for command in (opener, link):
        command.add_argument("--base", default="http://127.0.0.1:8000")
        command.add_argument("--section", default="", choices=["", "dashboard", "vit-live", "analysis", "results", "safety"])
    commands.add_parser("revoke-all", help="sign out every browser")
    commands.add_parser("rotate-key", help="replace the master token; also signs out every browser")
    creator = commands.add_parser("create-token", help="print a token for a tool, limited to one scope and some time")
    creator.add_argument("--scope", required=True, choices=sorted(security_config.ALL_SCOPES))
    creator.add_argument("--hours", type=float, default=security_config.SCOPED_TOKEN_SECONDS / 3600, help="how long it is valid, at most 2160")
    commands.add_parser("revoke-token", help="end one such token; it is read from the input, so it stays out of the command history")
    commands.add_parser("rotate-simulator-key", help="replace the key between Urban Flow and the corridor simulator")
    args = parser.parse_args(argv)

    if args.command == "revoke-all":
        print(f"Signed out {SESSIONS.revoke_all()} browser session(s).")
        return 0
    if args.command == "rotate-key":
        security_config.rotate_api_token()
        SESSIONS.revoke_all()
        print("The master token was replaced. Every browser has to sign in again.")
        return 0

    if args.command == "create-token":
        try:
            print(security_config.generate_scoped_token(args.scope, round(args.hours * 3600)))
        except ValueError as exc:
            parser.error(str(exc))
        return 0
    if args.command == "revoke-token":
        print("Paste the token and press Enter:", file=sys.stderr)
        if not security_config.revoke_scoped_token(sys.stdin.readline()):
            print("This is not a scoped token of this installation.")
            return 1
        print("The token was revoked.")
        return 0
    if args.command == "rotate-simulator-key":
        try:
            from sim_bridge_contracts import rotate_bridge_token
        except ImportError:
            print("The corridor simulator is not installed.")
            return 1
        try:
            rotate_bridge_token()
        except RuntimeError as exc:
            print(f"The key was not replaced: {exc}")
            return 1
        print("The key was replaced. Restart Urban Flow and the simulator to use the new one.")
        return 0

    if args.command == "link":
        print(login_url(args.base, args.section))
        return 0

    deadline = time.time() + args.wait
    while True:
        try:
            with urllib.request.urlopen(f"{args.base.rstrip('/')}/api/health", timeout=2) as answer:
                if answer.status == 200:
                    break
        except OSError:
            pass
        if time.time() >= deadline:
            print("Urban Flow is not running yet. Start it, then try again.")
            return 1
        time.sleep(0.5)
    webbrowser.open(login_url(args.base, args.section))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
