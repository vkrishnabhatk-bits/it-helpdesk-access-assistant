"""What both MCP servers share: the permission check, error codes that cross the wire, and the audit record.

A tool error reaches the client as text, so each one starts with a code in square brackets. The client
turns the code back into the exception the workflow expects:

    [access_denied] -> helpdesk.access.AccessDenied   (a rule or a missing permission; never retried)
    [not_found]     -> KeyError                       (same as the stand-ins)
    [invalid]       -> ValueError
    anything else   -> helpdesk.interfaces.Unavailable (may work on another attempt)
"""

from collections.abc import Callable
from functools import wraps
from typing import Any

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from helpdesk import access, audit
from helpdesk.mcp_servers import permissions

ACCESS_DENIED = "access_denied"
NOT_FOUND = "not_found"
INVALID = "invalid"


def tool_error(code: str, message: str) -> ToolError:
    return ToolError(f"[{code}] {message}")


def caller_token(ctx: Context) -> str | None:
    """The bearer token over HTTP. Only an in-process call, which has no HTTP request, may use `_meta`."""
    headers = ctx.headers
    if headers is not None:
        scheme, _, token = headers.get("authorization", "").partition(" ")
        return token.strip() if scheme.lower() == "bearer" else None
    return (ctx.request_context.meta or {}).get(permissions.META_KEY)


def audited(server: str, tool: str, scope: str) -> Callable:
    """Check the caller's permission, log the call, and turn refusals into coded tool errors.

    The tool function must take `ctx: Context`. This log is written by the server process itself, so it
    shows what really reached the tool, whatever the client says it sent.
    """

    def decorate(fn: Callable) -> Callable:
        @wraps(fn)
        def run(ctx: Context, **args: Any) -> Any:
            found = permissions.caller_of(caller_token(ctx))
            caller = found[0] if found else None
            if found is None or scope not in found[1]:
                reason = "No valid caller token." if found is None else f"Caller {caller!r} lacks {scope!r}."
                audit.record("mcp.refused", server=server, tool=tool, caller=caller, scope=scope,
                             args=args, reason=reason)
                raise tool_error(ACCESS_DENIED, f"{reason} {tool} needs the {scope} permission.")
            try:
                result = fn(ctx=ctx, **args)
            except access.AccessDenied as error:  # already in the audit log as access.denied
                audit.record("mcp.call", server=server, tool=tool, caller=caller, args=args, outcome=ACCESS_DENIED)
                raise tool_error(ACCESS_DENIED, str(error)) from error
            except ToolError as error:
                audit.record("mcp.call", server=server, tool=tool, caller=caller, args=args, outcome="error",
                             error=str(error))
                raise
            except Exception as error:
                audit.record("mcp.call", server=server, tool=tool, caller=caller, args=args, outcome="failed",
                             error=type(error).__name__)
                raise
            audit.record("mcp.call", server=server, tool=tool, caller=caller, args=args, outcome="ok")
            return result

        return run

    return decorate
