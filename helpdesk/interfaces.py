"""The seams between the four parts. Build against these; use `helpdesk.stubs` until a part is ready."""

from typing import Protocol

from helpdesk.models import AccessRequest, GovernanceDecision, RagAnswer, Session, Ticket, TicketStatus, User


class KnowledgeBase(Protocol):
    """Owner: Nagaraju (`helpdesk.rag`)."""

    def answer(self, question: str, session: Session) -> RagAnswer: ...


class GovernanceAgent(Protocol):
    """Owner: Nagaraju (`helpdesk.governance`). `extra` carries the reply to a NEEDS_INPUT question."""

    def review(self, request: AccessRequest, extra: str | None = None) -> GovernanceDecision: ...


class TicketingTools(Protocol):
    """Owner: Asritha (`helpdesk.mcp_servers`)."""

    def get_ticket(self, ticket_id: str) -> Ticket: ...

    def update_ticket(self, ticket_id: str, status: TicketStatus, resolution: str) -> Ticket: ...


class IdentityTools(Protocol):
    """Owner: Asritha (`helpdesk.mcp_servers`).

    `grant_access` takes only a request ID, so chat text can never choose the user or the access.
    """

    def get_user(self, user_id: str) -> User: ...

    def grant_access(self, request_id: str) -> AccessRequest: ...
