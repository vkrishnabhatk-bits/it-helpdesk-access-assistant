"""What both MCP servers share: error codes that cross the wire, and the server-side audit record.

A tool error reaches the client as text, so each one starts with a code in square brackets. The client
turns the code back into the exception the workflow expects:

    [access_denied] -> helpdesk.access.AccessDenied   (a rule refused it; never retried)
    [not_found]     -> KeyError                       (same as the stand-ins)
    [invalid]       -> ValueError
    anything else   -> helpdesk.interfaces.Unavailable (may work on another attempt)
"""

from collections.abc import Callable
from functools import wraps
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from helpdesk import access, audit

ACCESS_DENIED = "access_denied"
NOT_FOUND = "not_found"
INVALID = "invalid"


def tool_error(code: str, message: str) -> ToolError:
    return ToolError(f"[{code}] {message}")


def audited(server: str, tool: str) -> Callable:
    """Log every call the server receives, and turn rule refusals into coded tool errors.

    This log is written by the server process itself, so it shows what really reached the tool,
    whatever the client says it sent.
    """

    def decorate(fn: Callable) -> Callable:
        @wraps(fn)
        def run(**args: Any) -> Any:
            try:
                result = fn(**args)
            except access.AccessDenied as error:  # already in the audit log as access.denied
                audit.record("mcp.call", server=server, tool=tool, args=args, outcome=ACCESS_DENIED)
                raise tool_error(ACCESS_DENIED, str(error)) from error
            except ToolError as error:
                audit.record("mcp.call", server=server, tool=tool, args=args, outcome="error", error=str(error))
                raise
            except Exception as error:
                audit.record("mcp.call", server=server, tool=tool, args=args, outcome="failed",
                             error=type(error).__name__)
                raise
            audit.record("mcp.call", server=server, tool=tool, args=args, outcome="ok")
            return result

        return run

    return decorate
