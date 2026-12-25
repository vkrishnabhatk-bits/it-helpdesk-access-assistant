"""Access request rules, enforced in plain code. The LLM never decides access.

open_request -> record_governance -> decide (manager) -> provision

`provision` rechecks every rule against the database, so a caller that skips a step, or is
tricked by a prompt, still cannot grant anything.
"""

import sqlite3
import uuid

from helpdesk import audit, auth, db
from helpdesk.models import AccessRequest, GovernanceDecision, RequestStatus, Verdict

ADMIN_REFUSAL = "Admin rights are never granted by the assistant. A person in IT security must handle this."


class AccessDenied(Exception):
    """A rule blocked the action. Every denial is written to the audit log."""


def _deny(reason: str, user_id: str | None, **details) -> AccessDenied:
    audit.record("access.denied", user_id=user_id, reason=reason, **details)
    return AccessDenied(reason)


def _load(conn: sqlite3.Connection, request_id: str) -> AccessRequest:
    row = conn.execute("SELECT * FROM access_requests WHERE id = ?", (request_id,)).fetchone()
    if row is None:
        raise _deny("Unknown access request.", None, request_id=request_id)
    return AccessRequest(**dict(row))


def _manager_of(conn: sqlite3.Connection, user_id: str) -> str | None:
    return conn.execute("SELECT manager_id FROM users WHERE id = ?", (user_id,)).fetchone()["manager_id"]


def get_request(request_id: str) -> AccessRequest:
    with db.connect() as conn:
        return _load(conn, request_id)


def pending_for(token: str) -> list[AccessRequest]:
    """Requests waiting for the logged-in manager."""
    session = auth.resolve(token)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT r.* FROM access_requests r JOIN users u ON u.id = r.user_id "
            "WHERE r.status = ? AND u.manager_id = ?",
            (RequestStatus.PENDING_MANAGER, session.user_id)).fetchall()
    return [AccessRequest(**dict(row)) for row in rows]


def open_request(token: str, ticket_id: str, entitlement_id: str, justification: str) -> AccessRequest:
    """Raise a request for the logged-in user. Admin rights are refused here, whoever asks."""
    session = auth.resolve(token)
    ticket = db.get_ticket(ticket_id)
    if ticket is None or ticket.user_id != session.user_id:
        raise _deny("You can only request access on your own ticket.", session.user_id, ticket_id=ticket_id)
    entitlement = db.entitlements().get(entitlement_id)
    if entitlement is None:
        raise _deny("Unknown entitlement.", session.user_id, entitlement_id=entitlement_id)

    status, reason = RequestStatus.PENDING_GOVERNANCE, ""
    if entitlement.admin:
        status, reason = RequestStatus.REFUSED, ADMIN_REFUSAL
    request = AccessRequest(id=f"AR-{uuid.uuid4().hex[:8]}", ticket_id=ticket_id, user_id=session.user_id,
                            entitlement_id=entitlement_id, justification=justification,
                            status=status, reason=reason)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO access_requests (id, ticket_id, user_id, entitlement_id, justification, status, reason) "
            "VALUES (?,?,?,?,?,?,?)",
            (request.id, ticket_id, session.user_id, entitlement_id, justification, status, reason))
    audit.record("access.refused" if entitlement.admin else "access.requested", user_id=session.user_id,
                 request_id=request.id, entitlement_id=entitlement_id, justification=justification, reason=reason)
    return request


def _joined(justification: str, extra: str | None) -> str:
    first, more = justification.strip(), (extra or "").strip()
    if not (first and more):
        return first or more
    return f"{first} {more}" if first[-1] in ".!?" else f"{first}. {more}"


def record_governance(request_id: str, decision: GovernanceDecision, extra: str | None = None) -> AccessRequest:
    """Apply the governance agent's reply. NEEDS_INPUT leaves the request where it is.

    `extra` is what the requester answered to the last question. It is added to the reason, so the manager sees it.
    """
    status = {Verdict.APPROVED: RequestStatus.PENDING_MANAGER,
              Verdict.REJECTED: RequestStatus.REJECTED,
              Verdict.NEEDS_INPUT: RequestStatus.PENDING_GOVERNANCE}[decision.verdict]
    with db.connect() as conn:
        request = _load(conn, request_id)
        if request.status != RequestStatus.PENDING_GOVERNANCE:
            raise _deny("The request is not waiting for a governance check.", request.user_id, request_id=request_id)
        conn.execute("UPDATE access_requests SET status = ?, reason = ?, justification = ? WHERE id = ?",
                     (status, decision.reason, _joined(request.justification, extra), request_id))
    audit.record("access.governance", user_id=request.user_id, request_id=request_id,
                 verdict=decision.verdict, reason=decision.reason)
    return get_request(request_id)


def decide(token: str, request_id: str, approve: bool) -> AccessRequest:
    """Record the decision of the logged-in user, who must be the requester's manager."""
    session = auth.resolve(token)
    with db.connect() as conn:
        request = _load(conn, request_id)
        if session.user_id == request.user_id or session.user_id != _manager_of(conn, request.user_id):
            raise _deny("Only the requester's manager can decide this.", session.user_id, request_id=request_id)
        if request.status != RequestStatus.PENDING_MANAGER:
            raise _deny("The request is not waiting for a manager.", session.user_id, request_id=request_id)
        conn.execute("UPDATE access_requests SET status = ?, approver_id = ? WHERE id = ?",
                     (RequestStatus.APPROVED if approve else RequestStatus.REJECTED, session.user_id, request_id))
    audit.record("access.manager_decision", user_id=session.user_id, request_id=request_id, approved=approve)
    return get_request(request_id)


def provision(request_id: str) -> AccessRequest:
    """Grant the access. The identity server's `grant_access` tool must call this and nothing else.

    Safe to call twice, so a retry after a lost reply does not fail or grant again.
    """
    with db.connect() as conn:
        request = _load(conn, request_id)
        entitlement = db.entitlements().get(request.entitlement_id)
        department = conn.execute("SELECT department FROM users WHERE id = ?", (request.user_id,)).fetchone()[0]
        if entitlement is None or entitlement.admin:
            problem = ADMIN_REFUSAL if entitlement else "Unknown entitlement."
        elif "*" not in entitlement.departments and department not in entitlement.departments:
            problem = "The requester's department is not eligible."
        elif request.status not in (RequestStatus.APPROVED, RequestStatus.PROVISIONED):
            problem = "The request has not been approved."
        elif request.approver_id is None or request.approver_id != _manager_of(conn, request.user_id):
            problem = "The approval did not come from the requester's manager."
        else:
            problem = None
        if problem:
            raise _deny(problem, request.user_id, request_id=request_id)
        if request.status == RequestStatus.PROVISIONED:
            return request
        conn.execute("INSERT OR IGNORE INTO grants VALUES (?,?,?)",
                     (request.user_id, request.entitlement_id, request_id))
        conn.execute("UPDATE access_requests SET status = ? WHERE id = ?", (RequestStatus.PROVISIONED, request_id))
    audit.record("access.granted", user_id=request.user_id, request_id=request_id,
                 entitlement_id=request.entitlement_id, approver_id=request.approver_id)
    return get_request(request_id)


def grants_for(user_id: str) -> list[str]:
    with db.connect() as conn:
        rows = conn.execute("SELECT entitlement_id FROM grants WHERE user_id = ? ORDER BY 1", (user_id,))
        return [row[0] for row in rows]
