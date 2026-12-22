"""Login and sessions. Identity comes from here and never from chat text."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from helpdesk import audit, config, db
from helpdesk.models import Session


class AuthError(Exception):
    """The login failed, or the session is missing, unknown or expired."""


def hash_password(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(user_id: str, password: str) -> Session:
    with db.connect() as conn:
        row = conn.execute("SELECT salt, password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    salt = row["salt"] if row else "00" * 16
    matches = hmac.compare_digest(hash_password(password, salt), row["password_hash"] if row else "")
    if not matches:
        audit.record("login.failed", user_id=user_id if row else None)
        raise AuthError("Wrong user ID or password.")

    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + timedelta(hours=config.SESSION_HOURS)
    with db.connect() as conn:
        conn.execute("INSERT INTO sessions VALUES (?,?,?)",
                     (_hash_token(token), user_id, expires_at.isoformat()))
    audit.record("login.ok", user_id=user_id)
    return resolve(token)


def resolve(token: str) -> Session:
    """Turn a session token into the logged-in user, rereading their role from the database."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT s.user_id, s.expires_at, u.role, u.department FROM sessions s "
            "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?", (_hash_token(token),)
        ).fetchone()
    if row is None or datetime.fromisoformat(row["expires_at"]) <= datetime.now(UTC):
        raise AuthError("Please log in again.")
    return Session(token=token, **dict(row))


def logout(token: str) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))
