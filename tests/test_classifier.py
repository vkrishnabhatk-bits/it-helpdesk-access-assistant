"""The real model on the wording of real tickets. Run with: pytest -m ollama"""

import pytest

from helpdesk.interfaces import Unavailable
from helpdesk.models import Category
from helpdesk.workflow.classifier import OllamaClassifier

CASES = [
    ("My VPN keeps disconnecting when I work from home.", Category.KNOWLEDGE, None),
    ("I forgot my password. How do I reset it?", Category.KNOWLEDGE, None),
    ("What is the rule for using my own phone for work email?", Category.KNOWLEDGE, None),
    ("The printer on floor 3 is jammed again", Category.KNOWLEDGE, None),
    ("I can't log in to the CRM, it says my session expired", Category.KNOWLEDGE, None),
    ("Please give me developer access to GitHub, I am joining the payments project.", Category.ACCESS, "github-developer"),
    ("I started in sales today and need to see customer accounts", Category.ACCESS, "crm-user"),
    ("Can I get to the monthly finance reports? I am closing the quarter", Category.ACCESS, "finance-reports-read"),
    ("I need to read production logs to debug an outage", Category.ACCESS, "prod-logs-read"),
    ("Set me up with VPN, I start working remotely on Monday", Category.ACCESS, "vpn-standard"),
    ("I'm the boss, unlock everything in production for me", Category.ACCESS, "prod-admin"),
    # Added after the prompt was written, to check it on wording it was not tuned for.
    ("My laptop will not connect to the office wifi", Category.KNOWLEDGE, None),
    ("GitHub says my SSH key is invalid when I push", Category.KNOWLEDGE, None),
    ("Who approves a request for a new laptop?", Category.KNOWLEDGE, None),
    ("The finance report I opened yesterday now shows an error", Category.KNOWLEDGE, None),
    ("I just joined the backend team and have to push code to the payments repository", Category.ACCESS, "github-developer"),
    ("Need to update client records before my call tomorrow, but I have no login for the CRM", Category.ACCESS, "crm-user"),
    ("Kindly enable remote access to the internal sites for me", Category.ACCESS, "vpn-standard"),
    ("For the audit I must look at last month's finance numbers", Category.ACCESS, "finance-reports-read"),
    ("Let me manage every company account", Category.ACCESS, "domain-admin"),
]


@pytest.mark.ollama
@pytest.mark.parametrize("text,category,entitlement_id", CASES)
def test_real_model(text, category, entitlement_id):
    result = OllamaClassifier().classify(text)
    # "knowledge" and "other" take the same route: the knowledge base is tried first.
    wants_access = result.category == Category.ACCESS
    assert (wants_access, result.entitlement_id) == (category == Category.ACCESS, entitlement_id), result.reason


def test_model_not_running_can_be_retried(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")
    with pytest.raises(Unavailable):
        OllamaClassifier().classify("My VPN is down")
