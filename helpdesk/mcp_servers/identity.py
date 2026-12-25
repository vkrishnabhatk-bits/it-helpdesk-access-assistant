"""Identity MCP server: get_user (read) and grant_access (write).

Run it with:  python -m helpdesk.mcp_servers.identity   (listens on HELPDESK_IDENTITY_URL)

`grant_access` takes only an access request ID, so nothing typed in a chat can choose the user or the
access. It calls `helpdesk.access.provision` and nothing else; that function rechecks every rule
(approved by the requester's own manager, eligible department, never admin rights) against the database.
"""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from helpdesk import access, config, db
from helpdesk.mcp_servers._common import NOT_FOUND, audited, tool_error
from helpdesk.models import AccessRequest, User

NAME = "helpdesk-identity"

server = MCPServer(
    NAME,
    title="IT helpdesk identity",
    instructions="Look up a user with get_user. grant_access only carries out an access request that has "
                 "already passed the policy check and the requester's manager.",
)


@server.tool(
    title="Get user",
    annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False),
)
@audited(NAME, "get_user")
def get_user(user_id: str) -> User:
    """Read one user's directory record: department, role and manager. Changes nothing."""
    user = db.get_user(user_id)
    if user is None:
        raise tool_error(NOT_FOUND, f"No user {user_id!r}.")
    return user


@server.tool(
    title="Grant access",
    annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                                openWorldHint=False),
)
@audited(NAME, "grant_access")
def grant_access(request_id: str) -> AccessRequest:
    """Provision an approved access request. Refused unless every rule still holds. Safe to retry."""
    return access.provision(request_id)


if __name__ == "__main__":
    from helpdesk.mcp_servers import serve

    serve(server, config.IDENTITY_MCP_URL)
