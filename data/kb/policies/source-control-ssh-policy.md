---
doc_id: policy-dev-repo-ssh
title: Source Control and SSH Key Policy
roles: [employee, manager, it_staff]
---
1. Key Standard: Only Ed25519 or approved strong key types are permitted for Git SSH authentication.
2. Protection: Private keys must remain encrypted on local workstations and must never be pasted into tickets, chat messages, or shared drives.
3. Rotation & Revocation: Compromised or unused SSH keys must be revoked immediately from the source-control profile.
4. Least Privilege: Repository access is granted per project need and reviewed during role changes or offboarding.
