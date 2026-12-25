"""A2A access governance agent. Owner: Mopuri Nagaraju.

Runs as its own service with an Agent Card: python -m helpdesk.governance
The client side, `A2AGovernanceAgent`, implements `helpdesk.interfaces.GovernanceAgent`.
"""

from helpdesk.governance.agent import A2AGovernanceAgent
from helpdesk.governance.service import evaluate_governance

__all__ = ["A2AGovernanceAgent", "evaluate_governance"]
