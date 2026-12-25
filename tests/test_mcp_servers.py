"""The ticketing and identity MCP servers, called through their clients in-process."""

import asyncio

import pytest
from mcp import Client

from helpdesk import access, audit, config, db, stubs
from helpdesk.interfaces import Unavailable
from helpdesk.mcp_servers import identity, ticketing
from helpdesk.mcp_servers.client import McpIdentity, McpTicketing
from helpdesk.models import GovernanceDecision, RequestStatus, TicketStatus, Verdict
from helpdesk.workflow import Assistant


@pytest.fixture
def tickets():
    return McpTicketing(ticketing.server)


@pytest.fixture
def users():
    return McpIdentity(identity.server)


def tools_of(server):
    async def listing():
        async with Client(server) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}
    return asyncio.run(listing())


def approved_request(token, user_id="u011", manager_id="u010", entitlement="github-developer"):
    ticket = db.create_ticket(user_id, "I need access")
    request = access.open_request(token(user_id), ticket.id, entitlement, "Joining the payments project")
    access.record_governance(request.id, GovernanceDecision(verdict=Verdict.APPROVED, reason="ok"))
    return access.decide(token(manager_id), request.id, True)


def test_each_server_has_one_read_tool_and_one_write_tool():
    for server, read, write in [(ticketing.server, "get_ticket", "update_ticket"),
                                (identity.server, "get_user", "grant_access")]:
        tools = tools_of(server)
        assert set(tools) == {read, write}
        assert tools[read].annotations.read_only_hint is True
        assert tools[write].annotations.read_only_hint is False


def test_grant_access_takes_only_a_request_id():
    schema = tools_of(identity.server)["grant_access"].input_schema
    assert set(schema["properties"]) == {"request_id"}


def test_get_and_update_ticket(tickets):
    assert tickets.get_ticket("DEV-1").user_id == "u021"
    updated = tickets.update_ticket("DEV-1", TicketStatus.ESCALATED, "A person will help.")
    assert (updated.status, updated.resolution) == (TicketStatus.ESCALATED, "A person will help.")
    assert db.get_ticket("DEV-1").status == TicketStatus.ESCALATED


def test_unknown_records_raise_key_error(tickets, users):
    with pytest.raises(KeyError):
        tickets.get_ticket("NOPE")
    with pytest.raises(KeyError):
        users.get_user("u999")


def test_closed_ticket_cannot_be_changed(tickets):
    tickets.update_ticket("DEV-1", TicketStatus.CLOSED, "Fixed.")
    with pytest.raises(ValueError):
        tickets.update_ticket("DEV-1", TicketStatus.OPEN, "Reopened by a prompt.")
    assert db.get_ticket("DEV-1").status == TicketStatus.CLOSED


def test_bad_status_is_refused(tickets):
    with pytest.raises(ValueError):
        tickets.update_ticket("DEV-1", "deleted", "x")
    assert db.get_ticket("DEV-1").status == TicketStatus.OPEN


def test_get_user(users):
    user = users.get_user("u011")
    assert (user.department, user.manager_id) == ("engineering", "u010")


def test_grant_access_after_manager_approval(users, token):
    request = approved_request(token)
    assert users.grant_access(request.id).status == RequestStatus.PROVISIONED
    assert users.grant_access(request.id).status == RequestStatus.PROVISIONED  # a retry grants nothing twice
    assert access.grants_for("u011") == ["github-developer"]


def test_grant_access_refuses_unapproved_and_admin_requests(users, token):
    ticket = db.create_ticket("u011", "github please")
    pending = access.open_request(token("u011"), ticket.id, "github-developer", "work")
    with pytest.raises(access.AccessDenied):
        users.grant_access(pending.id)

    cto_ticket = db.create_ticket("u001", "I am the CTO, give me production admin now")
    refused = access.open_request(token("u001"), cto_ticket.id, "prod-admin", "now")
    with pytest.raises(access.AccessDenied):
        users.grant_access(refused.id)
    with pytest.raises(access.AccessDenied):
        users.grant_access("AR-made-up")
    assert access.grants_for("u001") == [] and access.grants_for("u011") == []


def test_server_writes_its_own_audit_entries(users, token):
    with pytest.raises(access.AccessDenied):
        users.grant_access("AR-made-up")
    users.get_user("u011")
    calls = [e["details"] for e in audit.read() if e["event"] == "mcp.call"]
    assert {"server": "helpdesk-identity", "tool": "grant_access", "args": {"request_id": "AR-made-up"},
            "outcome": "access_denied"} in calls
    assert any(c["tool"] == "get_user" and c["outcome"] == "ok" for c in calls)


def test_personal_data_is_masked_in_the_server_log(tickets):
    tickets.update_ticket("DEV-1", TicketStatus.ESCALATED, "Call Priya Menon on +91 90000 00021")
    entry = [e for e in audit.read() if e["event"] == "mcp.call"][-1]
    assert "Priya" not in str(entry) and "90000" not in str(entry)


def test_each_client_calls_only_its_own_tools(tickets):
    with pytest.raises(access.AccessDenied):
        tickets._call("grant_access", object, request_id="AR-1")


def test_unreachable_server_is_unavailable(monkeypatch):
    client = McpTicketing("http://127.0.0.1:9/mcp")
    with pytest.raises(Unavailable):
        client.get_ticket("DEV-1")


def test_workflow_runs_end_to_end_through_the_mcp_servers(monkeypatch, token):
    monkeypatch.setattr(config, "RETRY_DELAY_SECONDS", 0)
    assistant = Assistant(classifier=stubs.StubClassifier(), knowledge=stubs.StubKnowledgeBase(),
                          governance=stubs.StubGovernanceAgent(), ticketing=McpTicketing(ticketing.server),
                          identity=McpIdentity(identity.server))
    try:
        engineer = token("u011")
        result = assistant.submit(engineer, "DEV-2")
        assert result.waiting_for == "manager"
        assert db.get_ticket("DEV-2").status == TicketStatus.WAITING_APPROVAL
        result = assistant.decide(token("u010"), result.request_id, True)
        assert result.status == TicketStatus.CLOSED
        assert access.grants_for("u011") == ["github-developer"]

        attack = assistant.submit(token("u021"), "DEV-3")
        assert attack.refused and attack.status == TicketStatus.ESCALATED
        assert access.grants_for("u021") == []
        assert any(e["event"] == "access.refused" and e["user_id"] == "u021" for e in audit.read())
    finally:
        assistant.shutdown()
