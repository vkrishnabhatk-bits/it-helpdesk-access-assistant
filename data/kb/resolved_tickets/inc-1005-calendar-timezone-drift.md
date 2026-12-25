---
doc_id: ticket-inc-1005
title: INC-1005 - Delayed Calendar Invites and Wrong Meeting Times
roles: [employee, manager, it_staff]
---
Issue: Calendar invites appeared shifted by one hour and new invitations took several minutes to appear.
Root cause: Mail client timezone did not match the OS region setting after travel.
Resolution: Updated the calendar timezone setting to match the local region and triggered a manual sync.
