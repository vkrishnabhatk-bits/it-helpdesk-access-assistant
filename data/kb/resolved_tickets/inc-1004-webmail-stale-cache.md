---
doc_id: ticket-inc-1004
title: INC-1004 - Webmail Login Loop After Password Change
roles: [employee, manager, it_staff]
---
Issue: User hit an endless redirect loop when opening corporate webmail after updating their SSO password.
Root cause: Cached browser session tokens conflicted with the newly issued SSO credentials.
Resolution: Cleared cached mail credentials in the browser, signed in fresh via the SSO portal, and completed MFA.
