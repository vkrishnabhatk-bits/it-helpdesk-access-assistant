---
doc_id: ticket-inc-1011
title: INC-1011 - Account Locked After Failed Sign-Ins
roles: [employee, manager, it_staff]
---
Issue: User account remained locked after three consecutive failed login attempts.
Root cause: Automated lockout triggered by Password and MFA Policy after typoed credentials on mobile.
Resolution: Verified employee identity, unlocked the SSO account, and cleared the outdated saved password on the mobile client.
