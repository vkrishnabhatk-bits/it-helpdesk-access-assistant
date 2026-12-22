"""Ticketing and identity MCP servers. Owner: D Asritha.

The client side implements `helpdesk.interfaces.TicketingTools` and `IdentityTools`.
`grant_access` must call `helpdesk.access.provision`, which rechecks every rule.
"""
