"""The only way the workflow reaches an MCP tool. Each step may call just the tools it needs."""

from typing import Any

from helpdesk import access, audit
from helpdesk.interfaces import IdentityTools, TicketingTools

ALLOWED = {
    "load_ticket": {"get_ticket"},
    "ask_manager": {"get_user", "update_ticket"},
    "provision": {"grant_access"},
    "close": {"update_ticket"},
    "escalate": {"update_ticket"},
}


class ToolGate:
    def __init__(self, ticketing: TicketingTools, identity: IdentityTools):
        self._tools = {"get_ticket": ticketing.get_ticket, "update_ticket": ticketing.update_ticket,
                       "get_user": identity.get_user, "grant_access": identity.grant_access}

    def call(self, step: str, tool: str, state: dict, **args: Any) -> Any:
        """Check, log and make one call. Arguments that name a record must match the ticket in hand."""
        details = {"step": step, "tool": tool, **args}
        allowed = tool in ALLOWED.get(step, set())
        matches = all(state.get(key) == args[key] for key in ("ticket_id", "user_id", "request_id") if key in args)
        if not (allowed and matches):
            audit.record("tool.blocked", user_id=state["user_id"], call=details)
            raise access.AccessDenied(f"The step {step!r} may not make this {tool!r} call.")
        try:
            result = self._tools[tool](**args)
        except Exception as error:
            audit.record("tool.failed", user_id=state["user_id"], call=details, error=type(error).__name__)
            raise
        audit.record("tool.ok", user_id=state["user_id"], call=details)
        return result
