---
doc_id: ticket-inc-1003
title: INC-1003 - Lost Laptop VPN Session Revocation
roles: [manager, it_staff]
---
Issue: Manager reported a team member's company laptop missing during travel.
Root cause: Active MDM certificate and SSO refresh token remained valid on the lost device.
Resolution: IT revoked all active VPN sessions, invalidated SSO refresh tokens, and placed the device in remote-wipe status per Remote VPN Access Policy.
