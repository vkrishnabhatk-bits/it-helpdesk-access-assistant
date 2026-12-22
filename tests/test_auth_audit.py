from datetime import UTC, datetime, timedelta

import pytest

from helpdesk import audit, auth, db
from helpdesk.models import Role
from helpdesk.seed import DEMO_PASSWORD, seed


def test_login_gives_the_role_from_the_database():
    session = auth.login("u021", DEMO_PASSWORD)
    assert (session.user_id, session.role, session.department) == ("u021", Role.EMPLOYEE, "sales")
    assert auth.resolve(session.token) == session


@pytest.mark.parametrize("user_id,password", [("u021", "wrong"), ("nobody", DEMO_PASSWORD), ("", "")])
def test_bad_login_is_rejected_and_logged(user_id, password):
    with pytest.raises(auth.AuthError):
        auth.login(user_id, password)
    assert audit.read()[-1]["event"] == "login.failed"


def test_unknown_logged_out_and_expired_tokens_are_rejected(token):
    with pytest.raises(auth.AuthError):
        auth.resolve("u001")
    ended = token("u021")
    auth.logout(ended)
    with pytest.raises(auth.AuthError):
        auth.resolve(ended)
    expired = token("u021")
    with db.connect() as conn:
        conn.execute("UPDATE sessions SET expires_at = ?", ((datetime.now(UTC) - timedelta(1)).isoformat(),))
    with pytest.raises(auth.AuthError):
        auth.resolve(expired)


def test_tokens_are_not_stored_or_shown(token, runtime):
    value = token("u021")
    assert value.encode() not in (runtime / "helpdesk.db").read_bytes()
    assert value not in repr(auth.resolve(value))


def test_seeding_twice_keeps_existing_data(token):
    existing = token("u021")
    seed()
    assert auth.resolve(existing).user_id == "u021"


@pytest.mark.parametrize("text", [
    "Mail priya.menon@example.com", "Call +91 90000 00021", "Call 9000000021", "This is Priya Menon",
    "ask PRIYA about it", "my password is hunter2", "otp: 445566",
])
def test_personal_data_is_masked(text, runtime):
    audit.record("test", user_id="u021", text=text, nested=[{"email": "x", "note": text}])
    raw = (runtime / "audit.jsonl").read_text().lower()
    for private in ("priya", "menon", "example.com", "90000", "00021", "hunter2", "445566"):
        assert private not in raw
    assert "u021" in raw


@pytest.mark.parametrize("text", ["Ticket DEV-1 on 2026-12-22", "error 0x80070035 on port 8101", "AR-12345678"])
def test_ordinary_text_is_not_masked(text):
    assert audit.mask(text) == text
