"""Identity MCP server: get_user (read) and grant_access (write).

Run it with:  python -m helpdesk.mcp_servers.identity   (listens on HELPDESK_IDENTITY_URL)

`grant_access` takes only an access request ID, so nothing typed in a chat can choose the user or the
access. It calls `helpdesk.access.provision` and nothing else; that function rechecks every rule
(approved by the requester's own manager, eligible department, never admin rights) against the database.
"""

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from helpdesk import access, config, db
from helpdesk.mcp_servers._common import NOT_FOUND, audited, tool_error
from helpdesk.mcp_servers.permissions import IDENTITY_READ, IDENTITY_WRITE
from helpdesk.models import AccessRequest, User

NAME = "helpdesk-identity"

server = MCPServer(
    NAME,
    title="IT helpdesk identity",
    instructions="Look up a user with get_user (identity:read). grant_access needs identity:write and only "
                 "carries out an access request that has passed the policy check and the requester's manager.",
)


@server.tool(
    title="Get user",
    annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False),
)
@audited(NAME, "get_user", IDENTITY_READ)
def get_user(user_id: str, ctx: Context) -> User:
    """Read one user's directory record: department, role and manager. Needs identity:read."""
    user = db.get_user(user_id)
    if user is None:
        raise tool_error(NOT_FOUND, f"No user {user_id!r}.")
    return user


@server.tool(
    title="Grant access",
    annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                                openWorldHint=False),
)
@audited(NAME, "grant_access", IDENTITY_WRITE)
def grant_access(request_id: str, ctx: Context) -> AccessRequest:
    """Provision an approved access request. Needs identity:write.

    Refused unless every rule still holds. Safe to retry.
    """
    return access.provision(request_id)


if __name__ == "__main__":
    from helpdesk.mcp_servers import serve

    serve(server, config.IDENTITY_MCP_URL)
