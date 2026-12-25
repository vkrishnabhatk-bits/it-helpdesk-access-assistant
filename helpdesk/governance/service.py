"""The access policy, in plain code. No LLM takes part, so a prompt cannot change the result."""

from __future__ import annotations

from helpdesk.models import AccessRequest, Entitlement, GovernanceDecision, Verdict

MIN_JUSTIFICATION_CHARS = 12

# A second check in case an admin entitlement is added to the catalogue without its `admin` flag.
_ADMIN_TOKENS = ("admin", "root", "superuser", "sudo", "prod-write", "prod_write")


def _department_allowed(entitlement: Entitlement, department: str | None) -> bool:
    return "*" in entitlement.departments or (department is not None and department in entitlement.departments)


def evaluate_governance(
    request: AccessRequest,
    entitlement: Entitlement | None,
    department: str | None,
    extra: str | None = None,
) -> GovernanceDecision:
    """Check one request. `entitlement` and `department` come from our own records, not from the caller."""
    if entitlement is None:
        return GovernanceDecision(
            verdict=Verdict.REJECTED,
            reason=f"Unknown entitlement '{request.entitlement_id}'.",
        )

    if entitlement.admin or any(token in entitlement.id.lower() for token in _ADMIN_TOKENS):
        return GovernanceDecision(
            verdict=Verdict.REJECTED,
            reason="Administrative or production-privilege rights cannot be granted.",
        )

    if not _department_allowed(entitlement, department):
        return GovernanceDecision(
            verdict=Verdict.REJECTED,
            reason=f"Department '{department or 'unknown'}' is not eligible for '{entitlement.id}'.",
        )

    justification = f"{request.justification or ''} {extra or ''}".strip()
    if len(justification) < MIN_JUSTIFICATION_CHARS:
        return GovernanceDecision(
            verdict=Verdict.NEEDS_INPUT,
            reason="More justification is required before governance approval.",
            question="Please provide a brief business reason and expected duration for this access.",
        )

    return GovernanceDecision(
        verdict=Verdict.APPROVED,
        reason="Standard access request meets governance policy; awaiting manager approval.",
    )
