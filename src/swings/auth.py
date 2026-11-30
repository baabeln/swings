"""Single-user password authentication, expiring revocable sessions and mutation CSRF."""

import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from swings.config import Config
from swings.state import Store

COOKIE = "__Host-swings_session"
LOGIN_COOKIE = "__Host-swings_login"
SESSION_SECONDS = 8 * 60 * 60


@dataclass(frozen=True)
class Identity:
    """Opaque server-side session identity; no position data belongs in cookies."""

    session_id: str
    csrf: str


def serializer(config: Config) -> URLSafeTimedSerializer:
    """Password/session-secret rotation invalidates every old signed session."""
    return URLSafeTimedSerializer(config.session_secret + config.password_hash, salt="swings-v1")


def identity(request: Request) -> Identity | None:
    """Load a signature-verified, non-expired and non-revoked session."""
    config: Config = request.app.state.config
    store: Store = request.app.state.store
    now: datetime = request.app.state.clock()
    value = request.cookies.get(COOKIE)
    if not value:
        return None
    try:
        key = serializer(config).loads(value, max_age=SESSION_SECONDS)
    except BadSignature:
        return None
    if not isinstance(key, str):
        return None
    rows = store.rows(
        "SELECT id,csrf FROM sessions WHERE id=? AND expires_at>?", (key, now.isoformat())
    )
    return Identity(rows[0]["id"], rows[0]["csrf"]) if rows else None


async def authenticated(request: Request) -> Identity:
    """Protect every user-data route and require session-bound CSRF for mutations."""
    current = identity(request)
    if current is None:
        raise HTTPException(303, headers={"Location": "/login"})
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        form = await request.form(max_fields=100, max_part_size=16384)
        csrf = form.get("csrf")
        if not isinstance(csrf, str) or not hmac.compare_digest(csrf, current.csrf):
            raise HTTPException(403, "Session CSRF validation failed; reload the form")
    return current


def login_token(config: Config) -> str:
    """Issue a short-lived signed preauthentication form token."""
    return str(serializer(config).dumps(secrets.token_urlsafe(32), salt="swings-login"))


def verify_login_token(request: Request, token: str) -> None:
    """Bind login POST to the private form, preventing login CSRF."""
    cookie = request.cookies.get(LOGIN_COOKIE, "")
    if not cookie or not hmac.compare_digest(token, cookie):
        raise HTTPException(403, "Login CSRF validation failed; reload the form")
    try:
        serializer(request.app.state.config).loads(token, salt="swings-login", max_age=600)
    except BadSignature:
        raise HTTPException(403, "Login form expired; reload the form") from None


def password_login(
    store: Store, config: Config, password: str, client: str, now: datetime
) -> Identity:
    """Throttle failed logins persistently; issue a new server-side session on success."""
    attempts = store.rows("SELECT * FROM login_attempts WHERE client=?", (client,))
    failures = 0
    retry_at = now + timedelta(minutes=15)
    if attempts and datetime.fromisoformat(attempts[0]["retry_at"]) > now:
        failures = attempts[0]["failures"]
        retry_at = datetime.fromisoformat(attempts[0]["retry_at"])
        if failures >= 5:
            raise HTTPException(
                429,
                "Login temporarily throttled",
                headers={"Retry-After": str(max(1, int((retry_at - now).total_seconds())))},
            )
    verified = False
    try:
        verified = PasswordHasher().verify(config.password_hash, password)
    except (VerificationError, InvalidHashError):
        verified = False
    if not verified:
        with store.transaction() as connection:
            connection.execute(
                "INSERT INTO login_attempts VALUES(?,?,?) ON CONFLICT(client) "
                "DO UPDATE SET failures=excluded.failures,retry_at=excluded.retry_at",
                (client, failures + 1, retry_at.isoformat()),
            )
        raise HTTPException(401, "Password not accepted")
    current = Identity(secrets.token_urlsafe(32), secrets.token_urlsafe(32))
    with store.transaction() as connection:
        connection.execute("DELETE FROM login_attempts WHERE client=?", (client,))
        connection.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (
                current.session_id,
                current.csrf,
                (now + timedelta(seconds=SESSION_SECONDS)).isoformat(),
            ),
        )
    return current
