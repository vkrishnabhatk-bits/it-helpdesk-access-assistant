from __future__ import annotations

from typing import Any

from helpdesk.interfaces import Unavailable
from helpdesk.models import AccessRequest, Entitlement, GovernanceDecision, Verdict

AGENT_CARD: dict[str, Any] = {
    "name": "IT Access Governance Agent",
    "description": "Evaluates access requests against deterministic policy rules before manager approval.",
    "protocolVersion": "1.0",
    "version": "1.0.0",
    "capabilities": {"streaming": False, "pushNotifications": False},
    "skills": [
        {
            "id": "review-access-request",
            "name": "Review Access Request",
            "description": "Returns approved, rejected, or needs_input for an AccessRequest.",
            "inputModes": ["application/json"],
            "outputModes": ["application/json"],
        }
    ],
}

_ADMIN_TOKENS = (
    "admin",
    "root",
    "superuser",
    "sudo",
    "prod_write",
    "prod-admin",
    "global_admin",
)


def evaluate_governance(
    request: AccessRequest,
    entitlement: Entitlement | None = None,
    extra: str | None = None,
) -> GovernanceDecision:
    ent_id = (request.entitlement_id or "").strip().lower()
    justification = (request.justification or "").strip()
    if extra:
        extra_clean = extra.strip()
        if extra_clean:
            justification = f"{justification} {extra_clean}".strip() if justification else extra_clean

    # Hard rule: administrative or production-privilege rights are always rejected.
    if (entitlement is not None and entitlement.admin) or any(tok in ent_id for tok in _ADMIN_TOKENS):
        return GovernanceDecision(
            verdict=Verdict.REJECTED,
            reason="Administrative or production-privilege rights cannot be granted.",
        )

    # Require enough context before forwarding for manager approval.
    if len(justification) < 12:
        return GovernanceDecision(
            verdict=Verdict.NEEDS_INPUT,
            reason="More justification is required before governance approval.",
            question="Please provide a brief business reason and expected duration for this access.",
        )

    return GovernanceDecision(
        verdict=Verdict.APPROVED,
        reason="Standard access request meets governance policy; awaiting manager approval.",
    )


def handle_a2a_task(
    payload: dict[str, Any],
    entitlements_by_id: dict[str, Entitlement] | None = None,
) -> dict[str, Any]:
    protocol_version = str(payload.get("protocolVersion", "1.0"))
    if not protocol_version.startswith("1."):
        raise Unavailable(f"Unsupported A2A protocolVersion: {protocol_version!r}")

    params = payload.get("params") or {}
    message = params.get("message") or {}
    parts = message.get("parts") or []
    if not parts or not isinstance(parts[0], dict):
        raise Unavailable("A2A task payload missing message.parts[0].data")

    data = parts[0].get("data") or {}
    if "request" not in data:
        raise Unavailable("A2A task payload missing data.request")

    req = AccessRequest.model_validate(data["request"])
    extra = data.get("extra")
    ent = (entitlements_by_id or {}).get(req.entitlement_id)

    decision = evaluate_governance(req, entitlement=ent, extra=extra)
    return {
        "protocolVersion": "1.0",
        "status": {"state": "completed"},
        "decision": decision.model_dump(mode="json"),
    }
