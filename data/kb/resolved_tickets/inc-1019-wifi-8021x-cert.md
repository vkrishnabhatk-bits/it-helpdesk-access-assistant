---
title: "Resolved Ticket: CorpNet-5G auth failure after password change"
ticket_id: INC-1019
category: tickets
roles:
  - employee
  - contractor
  - manager
  - admin
---

# INC-1019: CorpNet-5G Authentication Failure After Password Change

- **Symptom:** Laptop repeatedly fails to connect to `CorpNet-5G` with an 802.1X authentication error right after a scheduled directory password reset.
- **Root Cause:** OS cached the previous password/certificate session for the wireless profile.
- **Resolution:** Forgot the `CorpNet-5G` profile, reconnected with the updated directory password, approved the MFA prompt, and ran `ipconfig /flushdns`. Connection restored immediately.
