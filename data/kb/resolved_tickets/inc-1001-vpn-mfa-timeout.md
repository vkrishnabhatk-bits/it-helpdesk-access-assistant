---
doc_id: ticket-inc-1001
title: INC-1001 - VPN MFA Prompt Timing Out
roles: [employee, manager, it_staff]
---
Issue: User could not complete corporate VPN sign-in; MFA push timed out with a clock-skew error.
Root cause: Laptop OS clock drifted 4 minutes behind UTC after waking from hibernation.
Resolution: Enabled automatic time synchronization in OS settings and retried SSO sign-in. VPN connected normally.
