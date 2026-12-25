"""Which parts the UI runs with, and the few read-only lookups the screens need.

HELPDESK_UI_MODE picks the parts:

    demo (default)  MCP servers in-process, stand-ins for the classifier, knowledge base and governance.
                    Needs nothing else running.
    live            MCP servers over HTTP (start them with `python -m helpdesk.mcp_servers`), the Ollama
                    classifier, the agentic RAG and the A2A governance agent. A part that cannot be loaded
                    falls back to its stand-in, and the sidebar says so.
"""

import os
from dataclasses import dataclass, field

from helpdesk import config, db, stubs
from helpdesk.mcp_servers import identity, ticketing
from helpdesk.mcp_servers.client import McpIdentity, McpTicketing
from helpdesk.models import Ticket, User
from helpdesk.workflow import Assistant


@dataclass
class Parts:
    assistant: Assistant
    labels: dict[str, str] = field(default_factory=dict)  # part -> what is running, for the sidebar


def mode() -> str:
    return os.getenv("HELPDESK_UI_MODE", "demo").lower()


def build(chosen: str | None = None) -> Parts:
    chosen = chosen or mode()
    labels: dict[str, str] = {}
    if chosen == "live":
        tools = McpTicketing(), McpIdentity()
        labels["MCP servers"] = f"HTTP: {config.TICKETING_MCP_URL}, {config.IDENTITY_MCP_URL}"
        classifier = _live("Classifier", labels, _ollama_classifier, stubs.StubClassifier)
        knowledge = _live("Knowledge base", labels, _agentic_rag, stubs.StubKnowledgeBase)
        governance = _live("Governance agent", labels, _a2a_governance, stubs.StubGovernanceAgent)
    else:
        tools = McpTicketing(ticketing.server), McpIdentity(identity.server)
        labels["MCP servers"] = "in-process"
        classifier, knowledge, governance = (stubs.StubClassifier(), stubs.StubKnowledgeBase(),
                                             stubs.StubGovernanceAgent())
        labels.update({"Classifier": "stand-in", "Knowledge base": "stand-in", "Governance agent": "stand-in"})
    assistant = Assistant(classifier=classifier, knowledge=knowledge, governance=governance,
                          ticketing=tools[0], identity=tools[1])
    return Parts(assistant, labels)


def _live(part: str, labels: dict[str, str], make, fallback):
    try:
        built, label = make()
    except Exception as error:  # not merged yet, or its service is down: say so and carry on
        labels[part] = f"stand-in ({type(error).__name__}: {error})"[:160]
        return fallback()
    labels[part] = label
    return built


def _ollama_classifier():
    from helpdesk.workflow.classifier import OllamaClassifier

    return OllamaClassifier(), f"Ollama {config.LLM_MODEL}"


def _agentic_rag():
    import chromadb

    from helpdesk.rag.engine import AgenticKnowledgeBase, OllamaRagLLM
    from helpdesk.rag.store import ChromaKBStore, ollama_embed_fn

    client = chromadb.PersistentClient(path=str(config.runtime_dir() / "chroma"))
    store = ChromaKBStore.from_kb_dir(config.DATA / "kb", client, ollama_embed_fn(model=config.EMBED_MODEL))
    return AgenticKnowledgeBase(store=store, llm=OllamaRagLLM(model=config.LLM_MODEL)), "agentic RAG"


def _a2a_governance():
    from helpdesk.governance.agent import A2AGovernanceAgent

    agent = A2AGovernanceAgent(config.GOVERNANCE_A2A_URL)
    card = agent.fetch_agent_card()
    return agent, f"A2A: {card.get('name', config.GOVERNANCE_A2A_URL)}"


# Read-only lookups for the screens. The workflow still makes every change.

def tickets_of(user_id: str) -> list[Ticket]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM tickets WHERE user_id = ? ORDER BY rowid DESC", (user_id,)).fetchall()
    return [Ticket(**dict(row)) for row in rows]


def escalated_tickets() -> list[Ticket]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM tickets WHERE status = 'escalated' ORDER BY rowid DESC").fetchall()
    return [Ticket(**dict(row)) for row in rows]


def users() -> list[User]:
    return [User(**row) for row in db.load_json("users.json")]


def has_reports(user_id: str) -> bool:
    return any(user.manager_id == user_id for user in users())
