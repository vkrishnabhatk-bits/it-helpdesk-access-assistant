"""Ticketing and identity MCP servers (spec 2026-07-28). Owner: D Asritha.

Two servers, each with one read tool and one write tool:

    helpdesk.mcp_servers.ticketing  get_ticket (read)  update_ticket (write)   HELPDESK_TICKETING_URL
    helpdesk.mcp_servers.identity   get_user (read)    grant_access (write)    HELPDESK_IDENTITY_URL

Start both with `python -m helpdesk.mcp_servers`. The workflow reaches them through
`helpdesk.mcp_servers.client.McpTicketing` and `McpIdentity`, which implement
`helpdesk.interfaces.TicketingTools` and `IdentityTools`. `grant_access` calls only
`helpdesk.access.provision`, which rechecks every rule.

Read and write tools need separate permissions (`permissions.py`): each call carries a caller token, and a
caller with only read scopes is refused by both write tools. The servers and the workflow must use the same
HELPDESK_RUNTIME folder, where the tokens are kept.
"""

from urllib.parse import urlsplit

from mcp.server.mcpserver import MCPServer


def serve(server: MCPServer, url: str) -> None:
    """Serve one MCP server over Streamable HTTP at the host, port and path in `url`."""
    parts = urlsplit(url)
    server.run("streamable-http", host=parts.hostname or "127.0.0.1", port=parts.port or 80,
               streamable_http_path=parts.path or "/mcp")
