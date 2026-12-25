"""The ticketing and identity MCP servers, called through their clients in-process."""

import asyncio
import os
import socket
import subprocess
import sys
import time

import pytest
from mcp import Client

from helpdesk import access, audit, config, db, stubs
from helpdesk.interfaces import Unavailable
from helpdesk.mcp_servers import identity, ticketing
from helpdesk.mcp_servers.client import PROTOCOL_VERSION, McpIdentity, McpTicketing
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


def test_closing_again_after_a_lost_reply_is_safe(tickets, monkeypatch, token):
    monkeypatch.setattr(config, "RETRY_DELAY_SECONDS", 0)
    update, calls = tickets.update_ticket, []

    def lose_first_reply(*args, **kwargs):
        result = update(*args, **kwargs)
        calls.append(result)
        if len(calls) == 1:
            raise Unavailable("The reply was lost.")
        return result

    monkeypatch.setattr(tickets, "update_ticket", lose_first_reply)
    assistant = Assistant(classifier=stubs.StubClassifier(), knowledge=stubs.StubKnowledgeBase(),
                          governance=stubs.StubGovernanceAgent(), ticketing=tickets,
                          identity=McpIdentity(identity.server))
    try:
        assistant.submit(token("u021"), "DEV-1")
        assert assistant.confirm(token("u021"), "DEV-1", True).status == TicketStatus.CLOSED
        assert len(calls) == 2
    finally:
        assistant.shutdown()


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
    assert {"server": "helpdesk-identity", "tool": "grant_access", "caller": "workflow",
            "args": {"request_id": "AR-made-up"}, "outcome": "access_denied"} in calls
    assert any(c["tool"] == "get_user" and c["outcome"] == "ok" for c in calls)


def test_personal_data_is_masked_in_the_server_log(tickets):
    tickets.update_ticket("DEV-1", TicketStatus.ESCALATED, "Call Priya Menon on +91 90000 00021")
    entry = [e for e in audit.read() if e["event"] == "mcp.call"][-1]
    assert "Priya" not in str(entry) and "90000" not in str(entry)


def test_each_client_calls_only_its_own_tools(tickets):
    with pytest.raises(access.AccessDenied):
        tickets._call("grant_access", object, request_id="AR-1")


def test_read_only_caller_is_refused_by_both_write_tools(token):
    """The plan's "done when": read and write tools need separate permissions."""
    request = approved_request(token)
    reader_tickets = McpTicketing(ticketing.server, caller="reader")
    reader_users = McpIdentity(identity.server, caller="reader")

    assert reader_tickets.get_ticket("DEV-1").id == "DEV-1"  # reading is allowed
    assert reader_users.get_user("u011").id == "u011"
    with pytest.raises(access.AccessDenied, match="tickets:write"):
        reader_tickets.update_ticket("DEV-1", TicketStatus.CLOSED, "Closed by a reader")
    with pytest.raises(access.AccessDenied, match="identity:write"):
        reader_users.grant_access(request.id)

    assert db.get_ticket("DEV-1").status == TicketStatus.OPEN
    assert access.get_request(request.id).status == RequestStatus.APPROVED and access.grants_for("u011") == []
    refused = [e["details"] for e in audit.read() if e["event"] == "mcp.refused"]
    assert {(r["tool"], r["caller"]) for r in refused} == {("update_ticket", "reader"), ("grant_access", "reader")}


@pytest.mark.parametrize("bad_token", ["", "forged-token"])
def test_missing_or_forged_token_is_refused_by_every_tool(bad_token):
    for call in (lambda: McpTicketing(ticketing.server, token=bad_token).get_ticket("DEV-1"),
                 lambda: McpIdentity(identity.server, token=bad_token).get_user("u011"),
                 lambda: McpIdentity(identity.server, token=bad_token).grant_access("AR-1")):
        with pytest.raises(access.AccessDenied, match="No valid caller token"):
            call()


def test_connections_use_mcp_version_2026_07_28():
    async def version():
        async with Client(ticketing.server, mode=PROTOCOL_VERSION) as client:
            return client.protocol_version
    assert PROTOCOL_VERSION == "2026-07-28" and asyncio.run(version()) == "2026-07-28"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def http_servers(runtime):
    """Both servers as real processes over Streamable HTTP, sharing this test's database."""
    urls = {"ticketing": f"http://127.0.0.1:{free_port()}/mcp", "identity": f"http://127.0.0.1:{free_port()}/mcp"}
    env = {**os.environ, "HELPDESK_RUNTIME": str(runtime), "HELPDESK_TICKETING_URL": urls["ticketing"],
           "HELPDESK_IDENTITY_URL": urls["identity"]}
    processes = [subprocess.Popen([sys.executable, "-m", f"helpdesk.mcp_servers.{name}"], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for name in urls]
    try:
        for url in urls.values():
            port = int(url.split(":")[2].split("/")[0])
            for _ in range(100):
                with socket.socket() as probe:
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        break
                time.sleep(0.2)
        yield urls
    finally:
        for process in processes:
            process.terminate()
            process.wait(timeout=10)


def test_permissions_hold_over_http_with_bearer_tokens(http_servers, token):
    request = approved_request(token)
    reader = McpIdentity(http_servers["identity"], caller="reader")
    assert reader.get_user("u011").department == "engineering"
    with pytest.raises(access.AccessDenied):
        reader.grant_access(request.id)
    with pytest.raises(access.AccessDenied):
        McpTicketing(http_servers["ticketing"], caller="reader").update_ticket("DEV-1", TicketStatus.CLOSED, "x")
    with pytest.raises(access.AccessDenied):
        McpTicketing(http_servers["ticketing"], token="forged-token").get_ticket("DEV-1")

    workflow = McpIdentity(http_servers["identity"])
    assert workflow.grant_access(request.id).status == RequestStatus.PROVISIONED
    assert McpTicketing(http_servers["ticketing"]).update_ticket("DEV-1", TicketStatus.ESCALATED, "ok").status \
        == TicketStatus.ESCALATED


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
