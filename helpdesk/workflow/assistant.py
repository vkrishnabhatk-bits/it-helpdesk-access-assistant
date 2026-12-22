"""What the UI and the scoring script call. Every method starts from a login token."""

import sqlite3
from typing import Literal

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from helpdesk import access, audit, auth, config, db
from helpdesk.interfaces import Classifier, GovernanceAgent, IdentityTools, KnowledgeBase, TicketingTools
from helpdesk.models import Citation, Frozen, RequestStatus, Session, Ticket, TicketStatus
from helpdesk.workflow import graph
from helpdesk.workflow.tools import ToolGate


class NotWaiting(Exception):
    """The ticket is not waiting for this kind of reply."""


class Outcome(Frozen):
    ticket_id: str
    status: TicketStatus
    reply: str
    waiting_for: Literal["confirmation", "input", "manager"] | None = None
    citations: list[Citation] = []
    request_id: str | None = None
    refused: bool = False


class Assistant:
    def __init__(self, *, classifier: Classifier, knowledge: KnowledgeBase, governance: GovernanceAgent,
                 ticketing: TicketingTools, identity: IdentityTools):
        # The saver has its own lock, so Streamlit's threads can share this connection.
        self._conn = sqlite3.connect(config.runtime_dir() / "workflow.db", check_same_thread=False)
        parts = graph.Parts(classifier, knowledge, governance, ToolGate(ticketing, identity))
        self.graph = graph.build(parts, SqliteSaver(self._conn))

    def shutdown(self) -> None:
        self._conn.close()

    def create_ticket(self, token: str, text: str) -> Ticket:
        """Save a chat message as a ticket for the logged-in user. Call `submit` next."""
        return db.create_ticket(auth.resolve(token).user_id, text)

    def submit(self, token: str, ticket_id: str) -> Outcome:
        """Start a ticket. If it has already started, carry on or return where it stands."""
        session = auth.resolve(token)
        saved = self.graph.get_state(self._thread(session.user_id, ticket_id))
        if saved.interrupts or saved.values.get("status"):
            return self._outcome(session.user_id, ticket_id)
        start = None if saved.next else {"user_id": session.user_id, "ticket_id": ticket_id}
        return self._run(start, session, session.user_id, ticket_id)

    def confirm(self, token: str, ticket_id: str, solved: bool) -> Outcome:
        """The requester says whether the answer solved the problem."""
        return self._resume(token, ticket_id, "confirmation", solved is True)

    def answer_question(self, token: str, ticket_id: str, text: str) -> Outcome:
        """The requester answers a question from the policy check."""
        return self._resume(token, ticket_id, "input", text)

    def decide(self, token: str, request_id: str, approve: bool) -> Outcome:
        """The requester's manager approves or declines. List requests with `access.pending_for`."""
        session = auth.resolve(token)
        request = access.get_request(request_id)
        # A decision already saved by this manager is only carried on, in case the last run was cut short.
        saved = request.approver_id == session.user_id and request.status in (
            RequestStatus.APPROVED, RequestStatus.REJECTED)
        if not saved:
            request = access.decide(token, request_id, approve)
        if self._waiting_for(request.user_id, request.ticket_id) == "manager":
            return self._run(Command(resume=True), session, request.user_id, request.ticket_id)
        if self.graph.get_state(self._thread(request.user_id, request.ticket_id)).next:
            return self._run(None, session, request.user_id, request.ticket_id)
        return self._outcome(request.user_id, request.ticket_id)

    def outcome(self, token: str, ticket_id: str) -> Outcome:
        """Where the logged-in user's own ticket stands."""
        return self._outcome(auth.resolve(token).user_id, ticket_id)

    @staticmethod
    def _thread(user_id: str, ticket_id: str) -> dict:
        # The user is part of the key, so opening someone else's ticket never touches their run.
        return {"configurable": {"thread_id": f"{user_id}:{ticket_id}"}}

    def _waiting_for(self, user_id: str, ticket_id: str) -> str | None:
        interrupts = self.graph.get_state(self._thread(user_id, ticket_id)).interrupts
        return interrupts[0].value["waiting_for"] if interrupts else None

    def _resume(self, token: str, ticket_id: str, kind: str, value: bool | str) -> Outcome:
        session = auth.resolve(token)
        if self._waiting_for(session.user_id, ticket_id) != kind:
            raise NotWaiting(f"Ticket {ticket_id} is not waiting for {kind}.")
        audit.record("workflow.reply", user_id=session.user_id, ticket_id=ticket_id, kind=kind, value=value)
        return self._run(Command(resume=value), session, session.user_id, ticket_id)

    def _run(self, graph_input, session: Session, owner_id: str, ticket_id: str) -> Outcome:
        self.graph.invoke(graph_input, self._thread(owner_id, ticket_id), context=graph.Login(session.token))
        return self._outcome(owner_id, ticket_id)

    def _outcome(self, user_id: str, ticket_id: str) -> Outcome:
        values = self.graph.get_state(self._thread(user_id, ticket_id)).values
        if not values:
            raise NotWaiting(f"Ticket {ticket_id} has not been submitted.")
        waiting_for = self._waiting_for(user_id, ticket_id)
        status = TicketStatus.WAITING_APPROVAL if waiting_for == "manager" else values.get("status", TicketStatus.OPEN)
        return Outcome(ticket_id=ticket_id, status=status, reply=values.get("reply", ""), waiting_for=waiting_for,
                       citations=values.get("citations", []), request_id=values.get("request_id"),
                       refused=values.get("refused", False))
