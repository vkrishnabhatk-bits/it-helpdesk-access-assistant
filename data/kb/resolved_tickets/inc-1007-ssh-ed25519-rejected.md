---
doc_id: ticket-inc-1007
title: INC-1007 - Git Clone Permission Denied (publickey)
roles: [employee, manager, it_staff]
---
Issue: Developer could not clone a private repository over SSH after switching laptops.
Root cause: Legacy RSA key was not uploaded to the source-control profile and SSH agent was not running.
Resolution: Generated a new Ed25519 keypair, added the public key to the user profile, and verified agent forwarding.
