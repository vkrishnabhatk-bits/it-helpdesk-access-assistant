"""Ticketing MCP server: get_ticket (read) and update_ticket (write).

Run it with:  python -m helpdesk.mcp_servers.ticketing   (listens on HELPDESK_TICKETING_URL)
"""

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from helpdesk import config, db
from helpdesk.mcp_servers._common import INVALID, NOT_FOUND, audited, tool_error
from helpdesk.mcp_servers.permissions import TICKETS_READ, TICKETS_WRITE
from helpdesk.models import Ticket, TicketStatus

NAME = "helpdesk-ticketing"

server = MCPServer(
    NAME,
    title="IT helpdesk ticketing",
    instructions="Read a ticket with get_ticket (tickets:read). update_ticket needs tickets:write, which only "
                 "the helpdesk workflow has.",
)


def _load(ticket_id: str) -> Ticket:
    ticket = db.get_ticket(ticket_id)
    if ticket is None:
        raise tool_error(NOT_FOUND, f"No ticket {ticket_id!r}.")
    return ticket


@server.tool(
    title="Get ticket",
    annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False),
)
@audited(NAME, "get_ticket", TICKETS_READ)
def get_ticket(ticket_id: str, ctx: Context) -> Ticket:
    """Read one ticket by its ID. Changes nothing. Needs tickets:read."""
    return _load(ticket_id)


@server.tool(
    title="Update ticket",
    annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True,
                                openWorldHint=False),
)
@audited(NAME, "update_ticket", TICKETS_WRITE)
def update_ticket(ticket_id: str, status: TicketStatus, resolution: str, ctx: Context) -> Ticket:
    """Set a ticket's status and the message the requester sees. Needs tickets:write.

    A closed ticket cannot be changed. Repeating the call that closed it is safe.
    """
    if len(resolution) > config.MAX_TICKET_CHARS:
        raise tool_error(INVALID, f"The resolution is longer than {config.MAX_TICKET_CHARS} characters.")
    ticket = _load(ticket_id)
    if ticket.status == TicketStatus.CLOSED:
        if (status, resolution) == (ticket.status, ticket.resolution):
            return ticket  # the workflow is retrying after a lost reply
        raise tool_error(INVALID, f"Ticket {ticket_id!r} is closed and cannot be changed.")
    with db.connect() as conn:
        conn.execute("UPDATE tickets SET status = ?, resolution = ? WHERE id = ?",
                     (TicketStatus(status), resolution, ticket_id))
    return _load(ticket_id)


if __name__ == "__main__":
    from helpdesk.mcp_servers import serve

    serve(server, config.TICKETING_MCP_URL)
