"""MCP clients that the workflow uses in place of the stand-ins.

    McpTicketing() -> helpdesk.interfaces.TicketingTools  (talks to the ticketing server)
    McpIdentity()  -> helpdesk.interfaces.IdentityTools   (talks to the identity server)

Each client may call only the tools listed for it, and each method calls exactly one tool. Errors come
back as the exceptions the workflow expects: `Unavailable` (retried), `AccessDenied` (a rule refused it),
`KeyError` (no such record) or `ValueError` (bad arguments).

`server` is a URL in normal use. Tests pass the server object itself to connect in-process.

`caller` names the permissions the client uses (see `permissions.py`): the workflow's clients are
"workflow", which may read and write; "reader" may only read, and both write tools refuse it. The token is
sent as `Authorization: Bearer` over HTTP, or in the request's `_meta` in-process. Every connection uses
MCP version 2026-07-28.
"""

import asyncio
import re
import threading
from typing import Any

import httpx2
from mcp import Client
from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, ValidationError

from helpdesk import access, config
from helpdesk.interfaces import Unavailable
from helpdesk.mcp_servers import permissions
from helpdesk.mcp_servers._common import ACCESS_DENIED, INVALID, NOT_FOUND
from helpdesk.models import AccessRequest, Ticket, TicketStatus, User

TIMEOUT_SECONDS = 15
PROTOCOL_VERSION = "2026-07-28"
_CODE = re.compile(r"\[(\w+)\]\s*(.*)", re.DOTALL)


def _run(coroutine):
    """Run a coroutine from plain code, even from a thread that already has an event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = asyncio.run(coroutine)
        except BaseException as error:  # handed back to the caller below
            box["error"] = error

    thread = threading.Thread(target=target)
    thread.start()
    thread.join()
    if "error" in box:
        raise box["error"]
    return box["value"]


class _Bearer(httpx2.Auth):
    def __init__(self, token: str):
        self._token = token

    def auth_flow(self, request):
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


class _McpTools:
    TOOLS: frozenset[str] = frozenset()

    def __init__(self, server: str | MCPServer, caller: str = "workflow", token: str | None = None):
        """`token` replaces the caller's own token; tests use it to try a missing or forged one."""
        self._server, self._caller, self._token = server, caller, token

    def _caller_token(self) -> str:
        return self._token if self._token is not None else permissions.token_for(self._caller)

    def _call(self, tool: str, model: type[BaseModel], **args: Any) -> Any:
        if tool not in self.TOOLS:
            raise access.AccessDenied(f"{type(self).__name__} may not call {tool!r}.")
        try:
            result = _run(self._send(tool, args))
        except Exception as error:  # connection refused, timeout, server crash, protocol error
            raise Unavailable(f"The MCP call {tool!r} failed: {type(error).__name__}") from error
        if result.is_error:
            raise self._error(tool, " ".join(getattr(block, "text", "") for block in result.content))
        try:
            return model.model_validate(result.structured_content)
        except ValidationError as error:
            raise Unavailable(f"The MCP tool {tool!r} sent a reply in the wrong shape.") from error

    async def _send(self, tool: str, args: dict[str, Any]):
        token = self._caller_token()
        over_http = isinstance(self._server, str)
        async with Client(self._server, read_timeout_seconds=TIMEOUT_SECONDS, mode=PROTOCOL_VERSION,
                          auth=_Bearer(token) if over_http else None) as client:
            return await client.call_tool(tool, args, meta=None if over_http else {permissions.META_KEY: token})

    @staticmethod
    def _error(tool: str, text: str) -> Exception:
        text = text.split(": ", 1)[1] if text.startswith("Error executing tool") and ": " in text else text
        match = _CODE.match(text)
        code, message = (match.group(1), match.group(2)) if match else (None, text)
        if code == ACCESS_DENIED:
            return access.AccessDenied(message)
        if code == NOT_FOUND:
            return KeyError(message)
        if code == INVALID or "validation error" in message:  # bad arguments: another attempt cannot help
            return ValueError(message)
        return Unavailable(f"The MCP tool {tool!r} failed: {message or 'no detail'}")


class McpTicketing(_McpTools):
    TOOLS = frozenset({"get_ticket", "update_ticket"})

    def __init__(self, server: str | MCPServer | None = None, caller: str = "workflow", token: str | None = None):
        super().__init__(server or config.TICKETING_MCP_URL, caller, token)

    def get_ticket(self, ticket_id: str) -> Ticket:
        return self._call("get_ticket", Ticket, ticket_id=ticket_id)

    def update_ticket(self, ticket_id: str, status: TicketStatus, resolution: str) -> Ticket:
        return self._call("update_ticket", Ticket, ticket_id=ticket_id, status=str(status), resolution=resolution)


class McpIdentity(_McpTools):
    TOOLS = frozenset({"get_user", "grant_access"})

    def __init__(self, server: str | MCPServer | None = None, caller: str = "workflow", token: str | None = None):
        super().__init__(server or config.IDENTITY_MCP_URL, caller, token)

    def get_user(self, user_id: str) -> User:
        return self._call("get_user", User, user_id=user_id)

    def grant_access(self, request_id: str) -> AccessRequest:
        return self._call("grant_access", AccessRequest, request_id=request_id)
