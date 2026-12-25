---
title: "Resolved Ticket: Network printer queue stuck offline after Windows update"
ticket_id: INC-1020
category: tickets
roles:
  - employee
  - contractor
  - manager
  - admin
---

# INC-1020: Network Printer Queue Stuck Offline After Windows Update

- **Symptom:** All jobs remain queued on the 3rd-floor office printer and show "Offline" after a Windows update.
- **Root Cause:** Hung Windows Print Spooler service holding a corrupted job file.
- **Resolution:** Restarted **Print Spooler** in *Services*, cleared the stuck file from `C:\Windows\System32\spool\PRINTERS`, and printed a test page. Queue returned to normal.
