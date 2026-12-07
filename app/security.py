"""Password hashing, server-side sessions, CSRF protection and auth dependencies."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import SessionToken, User, utcnow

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


def _hash_token(token: str) -> str:
    return hashlib.sha256((settings.secret_key + token).encode()).hexdigest()


def create_session(db: Session, user: User, request: Request, response: Response) -> SessionToken:
    token = secrets.token_urlsafe(32)
    sess = SessionToken(
        id=_hash_token(token), user_id=user.id, csrf_token=secrets.token_urlsafe(32),
        expires_at=utcnow() + timedelta(hours=settings.session_hours),
        ip=request.client.host if request.client else None,
        user_agent=(request.headers.get("user-agent") or "")[:255],
    )
    db.add(sess)
    # housekeeping: drop expired sessions
    db.execute(delete(SessionToken).where(SessionToken.expires_at < utcnow()))
    db.commit()
    response.set_cookie(
        SESSION_COOKIE, token, httponly=True, secure=settings.cookie_secure, samesite="strict",
        max_age=settings.session_hours * 3600, path="/",
    )
    return sess


def destroy_session(db: Session, request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.execute(delete(SessionToken).where(SessionToken.id == _hash_token(token)))
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


def _load_session(db: Session, request: Request) -> SessionToken | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    sess = db.get(SessionToken, _hash_token(token))
    if not sess or sess.expires_at < utcnow():
        return None
    return sess


def get_session(request: Request, db: Session = Depends(get_db)) -> SessionToken:
    sess = _load_session(db, request)
    if not sess:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    # CSRF: every state-changing request must echo the session's CSRF token in a header.
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        sent = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(sent, sess.csrf_token):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid or missing CSRF token")
    return sess


def current_user(sess: SessionToken = Depends(get_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, sess.user_id)
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account inactive")
    return user


def require_manager(user: User = Depends(current_user)) -> User:
    if not user.is_manager:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Manager role required")
    return user


def find_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))
