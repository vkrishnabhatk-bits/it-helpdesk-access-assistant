"""Append-only audit log with personal data masked. User IDs are kept so events can be traced."""

import json
import re
from datetime import UTC, datetime
from functools import cache
from typing import Any

from helpdesk import config, db

_PRIVATE_KEYS = {"name", "email", "phone", "password", "token", "salt", "password_hash"}
_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    (re.compile(r"(?<![\w-])\+?\d(?:[\s().-]?\d){8,14}(?!\w)"), "[phone]"),
    (re.compile(r"(?i)\b(password|passcode|otp|pin)\b(\s*(?:is|:|=)\s*)\S+"), r"\1\2[secret]"),
]


@cache
def _names() -> re.Pattern[str]:
    full = [row["name"] for row in db.load_json("users.json")]
    parts = {part for name in full for part in name.split()}
    ordered = sorted({*full, *parts}, key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(map(re.escape, ordered)) + r")\b", re.IGNORECASE)


def mask(value: Any) -> Any:
    """Return a copy of `value` with personal data and secrets replaced."""
    if isinstance(value, dict):
        return {k: "[masked]" if str(k).lower() in _PRIVATE_KEYS else mask(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [mask(v) for v in value]
    if isinstance(value, str):
        for pattern, replacement in _PATTERNS:
            value = pattern.sub(replacement, value)
        return _names().sub("[name]", value)
    return value


def record(event: str, user_id: str | None = None, **details: Any) -> None:
    """Log one event, for example record("tool.call", user_id="u100", tool="get_ticket")."""
    entry = {"time": datetime.now(UTC).isoformat(), "event": event, "user_id": user_id,
             "details": mask(details)}
    with (config.runtime_dir() / "audit.jsonl").open("a") as log:
        log.write(json.dumps(entry, default=str) + "\n")


def read() -> list[dict]:
    path = config.runtime_dir() / "audit.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
