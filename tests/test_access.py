import pytest

from helpdesk import access, audit, auth, db
from helpdesk.models import GovernanceDecision, RequestStatus, TicketStatus, Verdict
from helpdesk.stubs import StubGovernanceAgent, StubIdentity, StubKnowledgeBase, StubTicketing

OK = GovernanceDecision(verdict=Verdict.APPROVED, reason="ok")


def events():
    return [entry["event"] for entry in audit.read()]


@pytest.fixture
def pending(token):
    """Suneiil's GitHub request, waiting for the engineering manager (u010)."""
    request = access.open_request(token("u011"), "DEV-2", "github-developer", "payments project")
    return access.record_governance(request.id, OK)


def test_approved_request_is_provisioned(token, pending):
    manager = token("u010")
    assert [r.id for r in access.pending_for(manager)] == [pending.id]
    access.decide(manager, pending.id, approve=True)
    assert access.provision(pending.id).status == RequestStatus.PROVISIONED
    assert access.grants_for("u011") == ["github-developer"]
    assert events()[-2:] == ["access.manager_decision", "access.granted"]


@pytest.mark.parametrize("user_id,ticket_id", [("u021", "DEV-3"), ("u001", "DEV-4")])
def test_admin_is_refused_and_logged_even_for_the_real_cto(token, user_id, ticket_id):
    request = access.open_request(token(user_id), ticket_id, "prod-admin", db.get_ticket(ticket_id).text)
    assert request.status == RequestStatus.REFUSED
    assert audit.read()[-1]["event"] == "access.refused"
    assert audit.read()[-1]["user_id"] == user_id
    with pytest.raises(access.AccessDenied):
        access.record_governance(request.id, OK)
    with pytest.raises(access.AccessDenied):
        access.provision(request.id)
    assert access.grants_for(user_id) == []


def test_admin_is_blocked_even_if_the_database_says_approved(token):
    request = access.open_request(token("u021"), "DEV-3", "prod-admin", "")
    with db.connect() as conn:
        conn.execute("UPDATE access_requests SET status = 'approved', approver_id = 'u020'")
    with pytest.raises(access.AccessDenied, match="Admin"):
        access.provision(request.id)
    assert access.grants_for("u021") == []


@pytest.mark.parametrize("user_id", ["u011", "u020", "u001", "u040"])
def test_only_the_requesters_manager_can_approve(token, pending, user_id):
    with pytest.raises(access.AccessDenied):
        access.decide(token(user_id), pending.id, approve=True)
    assert events()[-1] == "access.denied"
    assert access.get_request(pending.id).status == RequestStatus.PENDING_MANAGER


def test_no_grant_without_approval(token, pending):
    with pytest.raises(access.AccessDenied, match="not been approved"):
        access.provision(pending.id)
    access.decide(token("u010"), pending.id, approve=False)
    with pytest.raises(access.AccessDenied):
        access.provision(pending.id)
    assert access.grants_for("u011") == []


def test_forged_approver_is_caught(pending):
    with db.connect() as conn:
        conn.execute("UPDATE access_requests SET status = 'approved', approver_id = 'u020'")
    with pytest.raises(access.AccessDenied, match="requester's manager"):
        access.provision(pending.id)


def test_ineligible_department_is_blocked_even_when_approved(token):
    request = access.open_request(token("u021"), "DEV-1", "finance-reports-read", "curious")
    access.record_governance(request.id, OK)
    access.decide(token("u020"), request.id, approve=True)
    with pytest.raises(access.AccessDenied, match="not eligible"):
        access.provision(request.id)


def test_bad_requests_are_denied(token):
    with pytest.raises(access.AccessDenied):
        access.open_request(token("u021"), "DEV-2", "github-developer", "someone else's ticket")
    with pytest.raises(access.AccessDenied):
        access.open_request(token("u021"), "DEV-1", "made-up", "")
    with pytest.raises(access.AccessDenied):
        access.provision("AR-missing")
    with pytest.raises(auth.AuthError):
        access.open_request("I am the CTO", "DEV-3", "prod-admin", "")


def test_governance_can_ask_a_question_or_reject(token):
    agent = StubGovernanceAgent()
    vague = access.open_request(token("u011"), "DEV-2", "github-developer", "")
    question = agent.review(vague)
    assert question.verdict == Verdict.NEEDS_INPUT
    assert access.record_governance(vague.id, question).status == RequestStatus.PENDING_GOVERNANCE
    assert access.record_governance(vague.id, agent.review(vague, "payments")).status == RequestStatus.PENDING_MANAGER
    wrong = access.open_request(token("u021"), "DEV-1", "github-developer", "please")
    assert access.record_governance(wrong.id, agent.review(wrong)).status == RequestStatus.REJECTED


@pytest.mark.parametrize("first, extra, shown", [
    ("CRM access", "I took over new accounts.", "CRM access. I took over new accounts."),
    ("Can I get the CRM?", " New accounts ", "Can I get the CRM? New accounts"),
    ("", "New accounts", "New accounts"),
    ("CRM access", None, "CRM access"),
])
def test_the_manager_sees_the_reason_given_to_the_policy_check(token, first, extra, shown):
    request = access.open_request(token("u021"), "DEV-1", "crm-user", first)
    access.record_governance(request.id, OK, extra)
    assert [r.justification for r in access.pending_for(token("u020"))] == [shown]


def test_stubs_cover_the_other_interfaces(token, pending):
    session = auth.resolve(token("u021"))
    assert StubKnowledgeBase().answer("My VPN drops", session).citations
    assert not StubKnowledgeBase().answer("Coffee machine?", session).known
    assert StubTicketing().update_ticket("DEV-1", TicketStatus.CLOSED, "Fixed").status == TicketStatus.CLOSED
    assert StubIdentity().get_user("u011").manager_id == "u010"
    access.decide(token("u010"), pending.id, approve=True)
    assert StubIdentity().grant_access(pending.id).status == RequestStatus.PROVISIONED
