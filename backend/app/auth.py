"""Sign-in: cookie sessions, CSRF protection, throttled password login, and the /auth endpoints.

Only SHA-256 digests of session and CSRF tokens are stored. Mutating requests must come from the
same origin and echo the session's CSRF token in the X-CSRF-Token header.
"""

import hashlib
import secrets
from datetime import timedelta
from typing import Annotated
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Header, Request, Response, Security
from fastapi.security import APIKeyCookie
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert

from . import models as m
from .core import Db, Strict, get_db, insert_row, require, response

SESSION_COOKIE = "acme_session"
COOKIE_PATH = "/api"
ROLE = "hr_manager"
LOGIN_WINDOW = timedelta(minutes=10)
MAX_LOGIN_ATTEMPTS = 10
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

session_cookie = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)
hasher = PasswordHasher()
# Verifying against a dummy hash for unknown accounts keeps login timing uniform.
DUMMY_HASH = hasher.hash("not-a-real-account-password")


class Login(Strict):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=512)


class User(BaseModel):
    id: str
    email: str
    role: str
    csrf_token: str


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def csrf_token(session_token):
    return digest("csrf:" + session_token)


def user_view(user_id, email, csrf):
    return {"id": user_id, "email": email, "role": ROLE, "csrf_token": csrf}


def origin_check(request):
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        require(
            parsed.scheme == request.url.scheme and parsed.netloc == request.url.netloc,
            "INVALID_ORIGIN",
            "Cross-origin requests are not permitted.",
            403,
        )


def authenticated(
    request: Request,
    token: Annotated[str | None, Security(session_cookie)],
    db: Annotated[object, Depends(get_db)],
    csrf_header: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
):
    """FastAPI dependency resolving the signed-in user; enforces CSRF on mutating requests."""
    require(token, "UNAUTHENTICATED", "Sign in to continue.", 401)
    session = (
        db.execute(
            select(m.sessions.c.user_id, m.sessions.c.csrf_hash, m.users.c.email)
            .join(m.users, m.users.c.id == m.sessions.c.user_id)
            .where(
                m.sessions.c.token_hash == digest(token),
                m.sessions.c.expires_at > m.utcnow(),
                m.users.c.active.is_(True),
            )
        )
        .mappings()
        .first()
    )
    require(session is not None, "UNAUTHENTICATED", "Session expired; sign in again.", 401)
    if request.method not in SAFE_METHODS:
        origin_check(request)
        require(
            secrets.compare_digest(digest(csrf_header or ""), session["csrf_hash"]),
            "CSRF_REQUIRED",
            "Missing or invalid CSRF token.",
            403,
        )
    return user_view(session["user_id"], session["email"], csrf_token(token))


Actor = Annotated[dict, Depends(authenticated)]


def _count_login_attempt(db, key, now):
    """Count one attempt against a throttle key within a rolling window; 429 when exhausted."""
    db.execute(
        insert(m.login_attempts)
        .values(key=key, attempts=0, reset_at=now + LOGIN_WINDOW)
        .on_conflict_do_nothing(index_elements=[m.login_attempts.c.key])
    )
    row = db.execute(select(m.login_attempts).where(m.login_attempts.c.key == key).with_for_update()).mappings().one()
    count = row["attempts"] if row["reset_at"] > now else 0
    require(count < MAX_LOGIN_ATTEMPTS, "LOGIN_RATE_LIMIT", "Too many login attempts; try again later.", 429)
    db.execute(
        update(m.login_attempts)
        .where(m.login_attempts.c.key == key)
        .values(attempts=count + 1, reset_at=row["reset_at"] if count else now + LOGIN_WINDOW)
    )


def login(request, db, email, password):
    """Verify credentials and open a session. Returns (session token, user view)."""
    origin_check(request)
    normalized = email.strip().lower()
    now = m.utcnow()
    # Throttle the source address and the account independently; sorted keys give a stable
    # lock order across concurrent attempts.
    client = request.client.host if request.client else "unknown"
    keys = sorted([digest("ip:" + client), digest("account:" + normalized)])
    for key in keys:
        _count_login_attempt(db, key, now)

    user = (
        db.execute(select(m.users).where(m.users.c.email == normalized, m.users.c.active.is_(True))).mappings().first()
    )
    try:
        valid = hasher.verify(user["password_hash"] if user else DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        valid = False
    if not user or not valid:
        db.commit()  # Keep the attempt counters even though the request fails.
        require(False, "INVALID_CREDENTIALS", "Invalid email or password.", 401)

    db.execute(delete(m.login_attempts).where(m.login_attempts.c.key.in_(keys)))
    previous = request.cookies.get(SESSION_COOKIE)
    if previous:
        db.execute(delete(m.sessions).where(m.sessions.c.token_hash == digest(previous)))
    token = secrets.token_urlsafe(32)
    csrf = csrf_token(token)
    insert_row(
        db,
        m.sessions,
        {
            "token_hash": digest(token),
            "user_id": user["id"],
            "csrf_hash": digest(csrf),
            "expires_at": now + timedelta(hours=request.app.state.config.session_hours),
        },
    )
    return token, user_view(user["id"], user["email"], csrf)


# --- Endpoints -----------------------------------------------------------------------------------

router = APIRouter()


@router.post("/auth/login", response_model=User)
def sign_in(body: Login, request: Request, db: Db):
    token, user = login(request, db, body.email, body.password)
    result = response(user)
    config = request.app.state.config
    result.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=config.session_hours * 3600,
        httponly=True,
        secure=config.secure_cookies,
        samesite="lax",
        path=COOKIE_PATH,
    )
    return result


@router.get("/auth/session", response_model=User)
def session(actor: Actor):
    return response(actor)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, actor: Actor, db: Db):
    db.execute(delete(m.sessions).where(m.sessions.c.token_hash == digest(request.cookies[SESSION_COOKIE])))
    result = Response(status_code=204)
    result.delete_cookie(SESSION_COOKIE, path=COOKIE_PATH)
    return result
