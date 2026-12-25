---
doc_id: ticket-inc-1013
title: INC-1013 - Unable to Download PDF Salary Slip
roles: [employee, manager, it_staff]
---
Issue: Employee received an access error when opening the monthly salary slip PDF.
Root cause: Browser SSO session lacked a recent MFA step-up required by the payroll portal.
Resolution: Signed out, re-authenticated with active MFA, and downloaded the statement from Payslips / Statements.
