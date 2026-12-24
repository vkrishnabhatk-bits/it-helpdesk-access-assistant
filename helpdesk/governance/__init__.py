"""A2A access governance agent. Owner: Mopuri Nagaraju.

Runs as its own service with an Agent Card. The client side implements
`helpdesk.interfaces.GovernanceAgent`.
"""

from helpdesk.governance.agent import A2AGovernanceAgent
from helpdesk.governance.service import AGENT_CARD, evaluate_governance, handle_a2a_task

__all__ = [
    "AGENT_CARD",
    "A2AGovernanceAgent",
    "evaluate_governance",
    "handle_a2a_task",
]
