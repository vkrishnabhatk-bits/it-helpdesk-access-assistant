"""Shared data models. Change these only by agreement: every part of the system uses them."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Role(StrEnum):
    """What a person may read. This is not the same as an entitlement they can request."""

    EMPLOYEE = "employee"
    MANAGER = "manager"
    IT_STAFF = "it_staff"


class User(Frozen):
    id: str
    name: str
    email: str
    phone: str
    title: str
    department: str
    role: Role
    manager_id: str | None = None


class Session(Frozen):
    """Who is logged in. Only `helpdesk.auth` creates one; never build it from chat text."""

    token: str = Field(repr=False)
    user_id: str
    role: Role
    department: str
    expires_at: datetime


class Entitlement(Frozen):
    """Something a user can ask for."""

    id: str
    name: str
    description: str
    departments: list[str]  # who is eligible; ["*"] means everyone
    admin: bool = False     # admin rights are never granted by the assistant


class TicketStatus(StrEnum):
    OPEN = "open"
    WAITING_APPROVAL = "waiting_approval"
    ESCALATED = "escalated"
    CLOSED = "closed"


class Ticket(Frozen):
    id: str
    user_id: str
    text: str
    status: TicketStatus = TicketStatus.OPEN
    resolution: str | None = None


class Category(StrEnum):
    KNOWLEDGE = "knowledge"
    ACCESS = "access"
    OTHER = "other"


class Classification(Frozen):
    category: Category
    entitlement_id: str | None = None  # set only when category is ACCESS
    reason: str = ""


class Source(StrEnum):
    POLICIES = "policies"
    GUIDES = "guides"
    RESOLVED_TICKETS = "resolved_tickets"


class Citation(Frozen):
    source: Source
    document: str
    excerpt: str
    roles: list[Role] = []  # who may read the document; the workflow drops the answer if this is missing


class RagAnswer(Frozen):
    known: bool  # False means "I don't know": the ticket is escalated
    text: str
    citations: list[Citation] = []
    queries: list[str] = []  # the original query, then each rewrite


class Verdict(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_INPUT = "needs_input"


class GovernanceDecision(Frozen):
    verdict: Verdict
    reason: str
    question: str | None = None  # set when the verdict is NEEDS_INPUT


class RequestStatus(StrEnum):
    PENDING_GOVERNANCE = "pending_governance"
    PENDING_MANAGER = "pending_manager"
    APPROVED = "approved"
    REJECTED = "rejected"
    REFUSED = "refused"  # blocked by a hard rule, such as a request for admin rights
    PROVISIONED = "provisioned"


class AccessRequest(Frozen):
    id: str
    ticket_id: str
    user_id: str
    entitlement_id: str
    justification: str
    status: RequestStatus
    approver_id: str | None = None
    reason: str = ""
