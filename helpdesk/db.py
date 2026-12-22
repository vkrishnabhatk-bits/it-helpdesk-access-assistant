"""SQLite store shared by the app and the MCP servers."""

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from helpdesk import config
from helpdesk.models import Entitlement, Ticket, User

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL,
    title TEXT NOT NULL, department TEXT NOT NULL, role TEXT NOT NULL,
    manager_id TEXT REFERENCES users(id), salt TEXT NOT NULL, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', resolution TEXT);
CREATE TABLE IF NOT EXISTS access_requests (
    id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES tickets(id),
    user_id TEXT NOT NULL REFERENCES users(id), entitlement_id TEXT NOT NULL,
    justification TEXT NOT NULL, status TEXT NOT NULL,
    approver_id TEXT REFERENCES users(id), reason TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS grants (
    user_id TEXT NOT NULL REFERENCES users(id), entitlement_id TEXT NOT NULL,
    request_id TEXT NOT NULL UNIQUE REFERENCES access_requests(id),
    PRIMARY KEY (user_id, entitlement_id));
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open a transaction: commits on success, rolls back on any exception."""
    conn = sqlite3.connect(config.runtime_dir() / "helpdesk.db", timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def load_json(name: str) -> list[dict]:
    return json.loads((config.DATA / name).read_text())


def entitlements() -> dict[str, Entitlement]:
    return {row["id"]: Entitlement(**row) for row in load_json("entitlements.json")}


def get_user(user_id: str) -> User | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return User(**{k: row[k] for k in User.model_fields}) if row else None


def get_ticket(ticket_id: str) -> Ticket | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    return Ticket(**dict(row)) if row else None


def create_ticket(user_id: str, text: str) -> Ticket:
    ticket = Ticket(id=f"T-{uuid.uuid4().hex[:8]}", user_id=user_id, text=text)
    with connect() as conn:
        conn.execute("INSERT INTO tickets (id, user_id, text, status) VALUES (?,?,?,?)",
                     (ticket.id, user_id, text, ticket.status))
    return ticket
