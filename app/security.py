"""Password hashing, server-side sessions, CSRF protection and auth dependencies."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User

SESSION_COOKIE = "tt_session"
CSRF_HEADER = "X-CSRF-Token"

# scrypt parameters (stdlib, memory-hard). n=2**14, r=8, p=1 ≈ 16 MB.
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64),
                            n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False


def validate_password_strength(pw: str) -> None:
    if len(pw) < 10 or pw.lower() == pw or pw.upper() == pw or not any(c.isdigit() for c in pw):
        raise HTTPException(422, "Password must be at least 10 characters and include upper-case, lower-case and a digit.")


@dataclass
class SessionInfo:
    user_id: int
    session_version: int
    sid: str
    expires: int

    @property
    def csrf_token(self) -> str:
        return hmac.new(settings.secret_key.encode(), f"csrf:{self.sid}".encode(), hashlib.sha256).hexdigest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload: str) -> str:
    return _b64(hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).digest())


def _encode(info: SessionInfo) -> str:
    payload = _b64(json.dumps({"u": info.user_id, "v": info.session_version, "s": info.sid, "e": info.expires},
                              separators=(",", ":")).encode())
    return f"{payload}.{_sign(payload)}"


def _decode(token: str) -> SessionInfo | None:
    """Signed, self-contained session token (stateless: works across server instances)."""
    try:
        payload, sig = token.split(".", 1)
        if not hmac.compare_digest(sig, _sign(payload)):
            return None
        d = json.loads(_unb64(payload))
        info = SessionInfo(user_id=int(d["u"]), session_version=int(d["v"]), sid=str(d["s"]), expires=int(d["e"]))
        return info if info.expires > int(time.time()) else None
    except Exception:
        return None


def create_session(db: Session, user: User, request: Request, response: Response) -> SessionInfo:
    info = SessionInfo(user_id=user.id, session_version=user.session_version or 0, sid=secrets.token_urlsafe(16),
                       expires=int(time.time()) + settings.session_hours * 3600)
    response.set_cookie(
        SESSION_COOKIE, _encode(info), httponly=True, secure=settings.cookie_secure, samesite="strict",
        max_age=settings.session_hours * 3600, path="/",
    )
    return info


def destroy_session(db: Session, request: Request, response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def revoke_all_sessions(user: User) -> None:
    """Invalidate every existing session of a user (password change/reset, deactivation)."""
    user.session_version = (user.session_version or 0) + 1


def get_session(request: Request) -> SessionInfo:
    token = request.cookies.get(SESSION_COOKIE)
    info = _decode(token) if token else None
    if not info:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    # CSRF: every state-changing request must echo the session's CSRF token in a header.
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        sent = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(sent, info.csrf_token):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid or missing CSRF token")
    return info


def current_user(sess: SessionInfo = Depends(get_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, sess.user_id)
    if not user or not user.is_active or (user.session_version or 0) != sess.session_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your session has ended. Please sign in again.")
    return user


def require_manager(user: User = Depends(current_user)) -> User:
    if not user.is_manager:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Manager role required")
    return user


def find_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))
