"""Optional sign-in through Authelia, and per-user listening data.

How sign-in works
-----------------
Only the /login path is put behind Authelia by the reverse proxy; everything
else stays open, so people can listen without signing in. After Authelia lets
someone through to /login, the proxy passes their identity in the Remote-User /
Remote-Name / Remote-Email / Remote-Groups headers. The app reads those headers
there and only there, and only when the request really came from a trusted
proxy (AUTH_TRUSTED_PROXIES), then gives the browser its own signed session
cookie. Every other request identifies the user by that cookie alone, so the
headers can't be forged by talking to the app directly.

Per-user data (resume positions, listened status, favorites) lives in SQLite
at $DATA_DIR/profiles.db. Unlike /cache, this is data worth backing up.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

log = logging.getLogger("uvicorn.error")

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
AUTH_MODE = os.environ.get("AUTH_MODE", "off").strip().lower()          # "authelia" or "off"
TRUSTED = [ipaddress.ip_network(n.strip(), strict=False)
           for n in os.environ.get("AUTH_TRUSTED_PROXIES", "").split(",") if n.strip()]
LOGOUT_URL = os.environ.get("AUTH_LOGOUT_URL", "").strip()              # e.g. https://auth.example.com/logout
H_USER = os.environ.get("AUTH_HEADER_USER", "Remote-User")
H_NAME = os.environ.get("AUTH_HEADER_NAME", "Remote-Name")
H_EMAIL = os.environ.get("AUTH_HEADER_EMAIL", "Remote-Email")
H_GROUPS = os.environ.get("AUTH_HEADER_GROUPS", "Remote-Groups")
COOKIE = "ml_session"
SESSION_DAYS = int(os.environ.get("AUTH_SESSION_DAYS", "90"))

router = APIRouter()
_db_lock = threading.Lock()
_db = None
_secret = b""


def enabled() -> bool:
    return AUTH_MODE == "authelia"


# ------------------------------------------------------------------ storage
def init():
    global _db, _secret
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _db = sqlite3.connect(DATA_DIR / "profiles.db", check_same_thread=False)
    _db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY, name TEXT, email TEXT, groups TEXT,
            created REAL, last_seen REAL);
        CREATE TABLE IF NOT EXISTS progress (
            username TEXT, path TEXT, position REAL, duration REAL, done INTEGER DEFAULT 0,
            label TEXT, updated REAL, PRIMARY KEY (username, path));
        CREATE TABLE IF NOT EXISTS favorites (
            username TEXT, path TEXT, added REAL, PRIMARY KEY (username, path));
    """)
    secret = os.environ.get("SESSION_SECRET", "").encode()
    if not secret:
        f = DATA_DIR / "session.key"
        if not f.exists():
            f.write_text(secrets.token_hex(32))
            f.chmod(0o600)
        secret = f.read_text().strip().encode()
    _secret = secret
    if enabled() and not TRUSTED:
        log.warning("AUTH_MODE=authelia but AUTH_TRUSTED_PROXIES is empty: sign-in is refused until it is set.")


def q(sql, args=(), one=False):
    with _db_lock:
        cur = _db.execute(sql, args)
        rows = cur.fetchall()
        _db.commit()
    return (rows[0] if rows else None) if one else rows


# ------------------------------------------------------------------ sessions
def _sign(payload: str) -> str:
    sig = hmac.new(_secret, payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(payload.encode()).decode() + "." + base64.urlsafe_b64encode(sig).decode()


def _unsign(token: str):
    try:
        p64, s64 = token.split(".", 1)
        payload = base64.urlsafe_b64decode(p64).decode()
        sig = base64.urlsafe_b64decode(s64)
    except Exception:
        return None
    if not hmac.compare_digest(sig, hmac.new(_secret, payload.encode(), hashlib.sha256).digest()):
        return None
    data = json.loads(payload)
    return data if data.get("exp", 0) > time.time() else None


def current_user(request: Request):
    """The signed-in username, or None. Only the session cookie counts here."""
    if not enabled():
        return None
    data = _unsign(request.cookies.get(COOKIE, ""))
    return data["u"] if data else None


def _require(request: Request) -> str:
    user = current_user(request)
    if not user:
        raise HTTPException(401, "Not signed in")
    return user


def _from_trusted_proxy(request: Request) -> bool:
    try:
        ip = ipaddress.ip_address(request.client.host)
    except (ValueError, AttributeError, TypeError):
        return False
    return any(ip in net for net in TRUSTED)


def _safe_next(nxt: str) -> str:
    # Only same-site paths, never another host.
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else "/"


# ------------------------------------------------------------------ routes
@router.get("/login")
def login(request: Request, next: str = "/"):
    if not enabled():
        return RedirectResponse("/", 303)
    if not TRUSTED:
        raise HTTPException(503, "Sign-in isn't set up yet: AUTH_TRUSTED_PROXIES is empty.")
    if not _from_trusted_proxy(request):
        raise HTTPException(403, "Sign-in must go through the reverse proxy (Authelia).")
    user = (request.headers.get(H_USER) or "").strip()
    if not user:
        raise HTTPException(401, "The proxy didn't pass a signed-in user. Is /login protected by Authelia?")
    now = time.time()
    q("""INSERT INTO users (username, name, email, groups, created, last_seen) VALUES (?, ?, ?, ?, ?, ?)
         ON CONFLICT(username) DO UPDATE SET name=excluded.name, email=excluded.email,
         groups=excluded.groups, last_seen=excluded.last_seen""",
      (user, request.headers.get(H_NAME), request.headers.get(H_EMAIL), request.headers.get(H_GROUPS), now, now))
    resp = RedirectResponse(_safe_next(next), 303)
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    resp.set_cookie(COOKIE, _sign(json.dumps({"u": user, "exp": now + SESSION_DAYS * 86400})),
                    max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=secure, path="/")
    log.info("Signed in: %s", user)
    return resp


@router.post("/api/logout")
def logout():
    resp = JSONResponse({"ok": True, "logout_url": LOGOUT_URL or None})
    resp.delete_cookie(COOKIE, path="/")
    return resp


@router.get("/api/me")
def me(request: Request):
    user = current_user(request)
    info = None
    if user:
        row = q("SELECT name, email FROM users WHERE username=?", (user,), one=True)
        if row is None:  # cookie for a user no longer in the database
            return {"auth": True, "user": None, "login": "/login"}
        info = {"username": user, "name": row[0] or user, "email": row[1]}
        q("UPDATE users SET last_seen=? WHERE username=?", (time.time(), user))
    return {"auth": enabled(), "user": info, "login": "/login" if enabled() else None}


@router.get("/api/state")
def state(request: Request):
    user = _require(request)
    progress = {
        path: {"position": pos, "duration": dur, "done": bool(done), "label": label, "updated": upd}
        for path, pos, dur, done, label, upd in
        q("SELECT path, position, duration, done, label, updated FROM progress WHERE username=?", (user,))
    }
    favs = [r[0] for r in q("SELECT path FROM favorites WHERE username=? ORDER BY added DESC", (user,))]
    return {"progress": progress, "favorites": favs}


class ProgressItem(BaseModel):
    path: str
    position: float = 0
    duration: float = 0
    done: bool = False
    label: str | None = None
    updated: float          # client time in ms since epoch; newest write wins


class ProgressBatch(BaseModel):
    items: list[ProgressItem]


@router.post("/api/progress")
def save_progress(request: Request, batch: ProgressBatch):
    user = _require(request)
    for it in batch.items[:500]:
        q("""INSERT INTO progress (username, path, position, duration, done, label, updated)
             VALUES (?, ?, ?, ?, ?, ?, ?)
             ON CONFLICT(username, path) DO UPDATE SET position=excluded.position, duration=excluded.duration,
               done=excluded.done, label=COALESCE(excluded.label, progress.label), updated=excluded.updated
             WHERE excluded.updated >= progress.updated""",
          (user, it.path, it.position, it.duration, int(it.done), it.label, it.updated))
    return {"ok": True}


class Favorite(BaseModel):
    path: str
    on: bool


@router.post("/api/favorites")
def set_favorite(request: Request, fav: Favorite):
    user = _require(request)
    if fav.on:
        q("INSERT OR IGNORE INTO favorites (username, path, added) VALUES (?, ?, ?)", (user, fav.path, time.time()))
    else:
        q("DELETE FROM favorites WHERE username=? AND path=?", (user, fav.path))
    return {"ok": True}


def login_url(next_path: str = "/") -> str:
    return "/login?next=" + quote(next_path, safe="/")
