"""Who may call which MCP tool. Read and write tools need separate permissions.

Each caller has a secret token and a set of scopes:

    workflow  tickets:read tickets:write identity:read identity:write   (the helpdesk workflow)
    reader    tickets:read identity:read                                (dashboards, reports, the UI's lookups)

Over HTTP the token travels in the standard `Authorization: Bearer <token>` header. An in-process call
(tests, the UI's demo mode) has no HTTP request, so the token travels in the request's `_meta` instead.
The tokens are made at random on first use and kept in `mcp_tokens.json` in the runtime folder, outside
the repository, so the servers and the workflow share them without any secret in the code.
"""

import hmac
import json
import os
import secrets

from helpdesk import config

TICKETS_READ, TICKETS_WRITE = "tickets:read", "tickets:write"
IDENTITY_READ, IDENTITY_WRITE = "identity:read", "identity:write"

CALLERS: dict[str, frozenset[str]] = {
    "workflow": frozenset({TICKETS_READ, TICKETS_WRITE, IDENTITY_READ, IDENTITY_WRITE}),
    "reader": frozenset({TICKETS_READ, IDENTITY_READ}),
}

META_KEY = "io.helpdesk/caller-token"


def _tokens() -> dict[str, str]:
    path = config.runtime_dir() / "mcp_tokens.json"
    tokens = json.loads(path.read_text()) if path.exists() else {}
    if set(CALLERS) - set(tokens):
        tokens = {name: tokens.get(name) or secrets.token_urlsafe(32) for name in CALLERS}
        path.write_text(json.dumps(tokens, indent=2))
        os.chmod(path, 0o600)
    return tokens


def token_for(caller: str) -> str:
    """The secret token of a known caller, for its MCP client."""
    if caller not in CALLERS:
        raise ValueError(f"Unknown MCP caller {caller!r}.")
    return _tokens()[caller]


def caller_of(token: str | None) -> tuple[str, frozenset[str]] | None:
    """The caller a token belongs to, and its scopes; None for a missing or unknown token."""
    if not token:
        return None
    for name, known in _tokens().items():
        if name in CALLERS and hmac.compare_digest(token.encode(), known.encode()):
            return name, CALLERS[name]
    return None
