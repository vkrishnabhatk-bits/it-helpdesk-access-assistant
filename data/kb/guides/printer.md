---
title: Network Printer Setup and Print Queue Fixes
category: guides
roles:
  - employee
  - contractor
  - manager
  - admin
---

# Network Printer Setup and Print Queue Fixes

## Adding a Network Printer
1. Confirm you are on the corporate network or approved office subnet.
2. Add the printer by its queue name or IPP/JetDirect address from the office print directory.
3. Print a test page to verify duplex, paper tray, and color defaults.

## Clearing Stuck Print Jobs
- **Windows:** Open *Services*, restart **Print Spooler**, and remove stuck jobs from `C:\Windows\System32\spool\PRINTERS` only if the queue remains wedged.
- **macOS:** Reset the printing system or delete and re-add the queue in *Printers & Scanners*.

## When to Escalate
Include the printer asset tag/location, driver/OS version, and exact error code (for example, paper jam, toner/fuser fault, or offline spooler).
