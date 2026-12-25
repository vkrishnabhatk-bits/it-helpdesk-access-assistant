---
doc_id: ticket-inc-1009
title: INC-1009 - Compromised SSH Private Key Revocation
roles: [manager, it_staff]
---
Issue: Developer accidentally pasted a private SSH key snippet into an internal support ticket.
Root cause: Key confidentiality breach under the Source Control and SSH Key Policy.
Resolution: IT revoked the compromised public key from all repositories, scrubbed the ticket attachment, and guided the user to generate a fresh Ed25519 keypair.
