---
doc_id: ticket-inc-1012
title: INC-1012 - Replaced Damaged MFA Hardware Key
roles: [manager, it_staff]
---
Issue: Staff member damaged their registered hardware security key and could not complete SSO login.
Root cause: Primary MFA factor was unusable; no backup authenticator was enrolled.
Resolution: Verified identity with the reporting manager, deprovisioned the damaged key, issued a temporary recovery window, and enrolled a replacement key.
