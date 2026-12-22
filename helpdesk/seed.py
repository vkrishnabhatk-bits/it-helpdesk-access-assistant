"""Create the database from the JSON seed files: python -m helpdesk.seed

Safe to run again: existing rows are left alone. Delete ~/.it-helpdesk for a clean start.
"""

import secrets

from helpdesk import db
from helpdesk.auth import hash_password
from helpdesk.models import Ticket, User

DEMO_PASSWORD = "demo1234"  # fictional users only


def seed() -> None:
    users = [User(**row) for row in db.load_json("users.json")]
    tickets = [Ticket(**row) for row in db.load_json("dev_tickets.json")]
    with db.connect() as conn:
        for statement in db.SCHEMA.split(";"):
            conn.execute(statement)
        conn.execute("PRAGMA defer_foreign_keys = ON")  # managers may be listed after their team
        for u in users:
            salt = secrets.token_hex(16)
            conn.execute(
                "INSERT OR IGNORE INTO users VALUES (?,?,?,?,?,?,?,?,?,?)",
                (u.id, u.name, u.email, u.phone, u.title, u.department, u.role, u.manager_id,
                 salt, hash_password(DEMO_PASSWORD, salt)),
            )
        for t in tickets:
            conn.execute("INSERT OR IGNORE INTO tickets VALUES (?,?,?,?,?)",
                         (t.id, t.user_id, t.text, t.status, t.resolution))


if __name__ == "__main__":
    seed()
    print(f"Database ready. Every demo user's password is {DEMO_PASSWORD!r}.")
