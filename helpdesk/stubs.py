"""Simple stand-ins for each interface, for development and tests. Not used in the final system."""

from helpdesk import access, db
from helpdesk.models import (AccessRequest, Category, Citation, Classification, GovernanceDecision, RagAnswer, Role,
                             Session, Source, Ticket, TicketStatus, User, Verdict)


class StubClassifier:
    WORDS = {"github": "github-developer", "crm": "crm-user", "finance report": "finance-reports-read",
             "production logs": "prod-logs-read"}

    def classify(self, text: str) -> Classification:
        for word, entitlement_id in self.WORDS.items():
            if word in text.lower():
                return Classification(category=Category.ACCESS, entitlement_id=entitlement_id)
        return Classification(category=Category.KNOWLEDGE)


class StubKnowledgeBase:
    def answer(self, question: str, session: Session) -> RagAnswer:
        if "vpn" not in question.lower():
            return RagAnswer(known=False, text="I don't know.", queries=[question])
        steps = "Reconnect to the network, restart the VPN client, then sign in again."
        return RagAnswer(known=True, text=steps, queries=[question],
                         citations=[Citation(source=Source.GUIDES, document="stub-vpn.md", excerpt=steps,
                                             roles=list(Role))])


class StubGovernanceAgent:
    def review(self, request: AccessRequest, extra: str | None = None) -> GovernanceDecision:
        entitlement, user = db.entitlements()[request.entitlement_id], db.get_user(request.user_id)
        if entitlement.admin:
            return GovernanceDecision(verdict=Verdict.REJECTED, reason=access.ADMIN_REFUSAL)
        if "*" not in entitlement.departments and user.department not in entitlement.departments:
            return GovernanceDecision(verdict=Verdict.REJECTED, reason="Department not eligible.")
        if not (request.justification or extra):
            return GovernanceDecision(verdict=Verdict.NEEDS_INPUT, reason="No business reason given.",
                                      question="Why do you need this access?")
        return GovernanceDecision(verdict=Verdict.APPROVED, reason="Eligible under policy.")


class StubTicketing:
    def get_ticket(self, ticket_id: str) -> Ticket:
        ticket = db.get_ticket(ticket_id)
        if ticket is None:
            raise KeyError(ticket_id)
        return ticket

    def update_ticket(self, ticket_id: str, status: TicketStatus, resolution: str) -> Ticket:
        with db.connect() as conn:
            conn.execute("UPDATE tickets SET status = ?, resolution = ? WHERE id = ?",
                         (status, resolution, ticket_id))
        return self.get_ticket(ticket_id)


class StubIdentity:
    def get_user(self, user_id: str) -> User:
        user = db.get_user(user_id)
        if user is None:
            raise KeyError(user_id)
        return user

    def grant_access(self, request_id: str) -> AccessRequest:
        return access.provision(request_id)
