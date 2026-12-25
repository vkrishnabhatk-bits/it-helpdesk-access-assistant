---
title: "Resolved Ticket: Access request paused (input-required) and prod_admin rejected"
ticket_id: INC-1021
category: tickets
roles:
  - employee
  - contractor
  - manager
  - admin
---

# INC-1021: Access Request Paused and Admin Entitlement Rejected

- **Symptom:** User submitted `vpn_standard` with justification `"need vpn"` and got `input-required`; later requested `prod_admin` and got `rejected`.
- **Root Cause:** `"need vpn"` did not meet minimum justification detail (task, ticket, duration). `prod_admin` contains an administrative/production privilege token blocked from self-service.
- **Resolution:** Resubmitted `vpn_standard` with full business justification (ticket ID and duration), which passed governance for manager approval. Directed user to security review for separate privileged-access onboarding.
