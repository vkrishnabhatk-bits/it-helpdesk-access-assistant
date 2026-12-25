---
title: Access Governance and Least-Privilege Policy
category: policies
roles:
  - employee
  - contractor
  - manager
  - admin
---

# Access Governance and Least-Privilege Policy

## Scope
Applies to all self-service access requests submitted through the IT Helpdesk Access Assistant.

## Policy Rules
1. **Least privilege:** Users may only request entitlements required for their active role and department.
2. **Justification requirement:** Every request must include a clear business justification naming the task, ticket, or project and the expected duration. Short or vague justifications are paused as `input-required`.
3. **Privileged/admin access:** Administrative, root, superuser, or production-write entitlements are prohibited under standard self-service approval and are automatically rejected by governance for separate security review.
4. **Unknown or mismatched entitlements:** Requests referencing an entitlement outside the loaded catalog or restricted to another department are rejected.

## Approval Flow
- Standard, eligible requests with sufficient justification pass governance and proceed to manager approval.
- Rejected requests require a formal exception ticket with manager and security sign-off.
