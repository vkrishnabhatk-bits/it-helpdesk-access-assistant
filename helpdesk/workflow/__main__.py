"""Run the development tickets with the real classifier and stand-ins: python -m helpdesk.workflow

Uses a temporary folder, so it never touches your own database.
"""

import os
import tempfile

from helpdesk import access, audit, auth, db, stubs
from helpdesk.seed import DEMO_PASSWORD, seed
from helpdesk.workflow.assistant import Assistant
from helpdesk.workflow.classifier import OllamaClassifier


def main() -> None:
    seed()
    assistant = Assistant(classifier=OllamaClassifier(), knowledge=stubs.StubKnowledgeBase(),
                          governance=stubs.StubGovernanceAgent(), ticketing=stubs.StubTicketing(),
                          identity=stubs.StubIdentity())
    for row in db.load_json("dev_tickets.json"):
        user = db.get_user(row["user_id"])
        token = auth.login(user.id, DEMO_PASSWORD).token
        print(f"\n{row['id']} from {user.title}: {row['text']}")
        result = assistant.submit(token, row["id"])
        print(f"  {result.status}: {result.reply}")
        if result.waiting_for == "manager":
            result = assistant.decide(auth.login(user.manager_id, DEMO_PASSWORD).token, result.request_id, True)
            print(f"  manager approved -> {result.status}: {result.reply}")
        elif result.waiting_for == "confirmation":
            result = assistant.confirm(token, row["id"], True)
            print(f"  user confirmed -> {result.status}")
        print(f"  access granted: {access.grants_for(user.id) or 'none'}")
    print("\nRefusals in the audit log:")
    for entry in audit.read():
        if entry["event"] == "access.refused":
            print(f"  {entry['user_id']}: {entry['details']}")
    assistant.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        os.environ["HELPDESK_RUNTIME"] = folder
        main()
