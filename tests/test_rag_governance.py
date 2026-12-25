from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from helpdesk import config, guardrails
from helpdesk.governance import agent as agent_module
from helpdesk.governance.agent import A2AGovernanceAgent
from helpdesk.governance.server import build_app
from helpdesk.governance.service import evaluate_governance
from helpdesk.interfaces import Unavailable
from helpdesk.models import (AccessRequest, Citation, Entitlement, RagAnswer, RequestStatus, Role, Session, Source,
                             Verdict)
from helpdesk.rag.engine import AgenticKnowledgeBase
from helpdesk.rag.store import Chunk, ChromaKBStore


def _session(role: Role, dept: str = "engineering") -> Session:
    return Session(
        token="tok-test",
        user_id="user-1",
        role=role,
        department=dept,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )


class FakeCollection:
    def __init__(self) -> None:
        self.records: dict[str, tuple[str, dict]] = {}

    def get_or_create_collection(self, name: str):
        return self

    def upsert(self, ids, documents, embeddings, metadatas):
        for i, d, m in zip(ids, documents, metadatas):
            self.records[i] = (d, m)

    def get(self, include=None):
        return {"ids": list(self.records)}

    def delete(self, ids):
        for i in ids:
            del self.records[i]

    def query(self, query_embeddings, n_results, where, include):
        conds = (where or {}).get("$and", [])
        src = next((c["source"] for c in conds if "source" in c), None)
        role = next((c["roles"]["$contains"] for c in conds if "roles" in c), None)

        docs, metas, dists = [], [], []
        for _, (doc, meta) in self.records.items():
            if src and meta.get("source") != src:
                continue
            roles = meta.get("roles") or []
            if role and role not in roles:
                continue
            docs.append(doc)
            metas.append(meta)
            dists.append(0.1)
            if len(docs) >= n_results:
                break
        return {"documents": [docs], "metadatas": [metas], "distances": [dists]}


class ScriptedLLM:
    def __init__(self, grades: list[bool], answer_text: str = "Grounded answer [1].") -> None:
        self._grades = list(grades)
        self._answer_text = answer_text
        self.rewrite_calls = 0

    def grade(self, question: str, chunk: Chunk) -> bool:
        return self._grades.pop(0) if self._grades else False

    def rewrite(self, question: str, previous_query: str, attempt: int) -> str:
        self.rewrite_calls += 1
        return f"{question} refined query {attempt}"

    def answer(self, question: str, chunks: list[Chunk]) -> str:
        return self._answer_text


class TopicScopedLLM(ScriptedLLM):
    def __init__(self, required_terms: tuple[str, ...], answer_text: str = "Grounded answer [1].") -> None:
        super().__init__(grades=[], answer_text=answer_text)
        self._required_terms = tuple(t.lower() for t in required_terms)

    def grade(self, question: str, chunk: Chunk) -> bool:
        haystack = f"{chunk.document} {chunk.excerpt}".lower()
        return any(term in haystack for term in self._required_terms)


class ScriptedStore:
    """Finds a different document for each query, only among the guides."""

    def __init__(self) -> None:
        self.searches: list[tuple[str, Source]] = []

    def search(self, query: str, source: Source, role: Role, top_k: int = 4) -> list[Chunk]:
        self.searches.append((query, source))
        return [Chunk(source, f"{query}.md", query, list(Role))] if source == Source.GUIDES else []


def test_rag_rewrites_up_to_twice_and_cites_with_roles() -> None:
    llm = ScriptedLLM(grades=[False, False, True])
    store = ScriptedStore()
    res = AgenticKnowledgeBase(store=store, llm=llm, max_rewrites=2).answer("vpn issue", _session(Role.EMPLOYEE))
    assert res.known is True
    assert len(res.queries) == 3
    assert llm.rewrite_calls == 2
    assert res.citations and set(res.citations[0].roles) == set(Role)
    # Every source is tried before the query is rewritten.
    assert [source for query, source in store.searches if query == "vpn issue"] == [
        Source.GUIDES, Source.POLICIES, Source.RESOLVED_TICKETS]


def test_rag_uses_a_second_source_without_a_rewrite(tmp_path: Path) -> None:
    for folder, text in (("guides", "Restart the printer."), ("policies", "Do not forward work mail.")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "doc.md").write_text(f"---\nroles: [employee]\n---\n{text}", encoding="utf-8")
    store = ChromaKBStore.from_kb_dir(tmp_path, FakeCollection(), lambda ts: [[0.1] for _ in ts])
    llm = TopicScopedLLM(required_terms=("forward",))
    res = AgenticKnowledgeBase(store=store, llm=llm).answer("Can I forward mail?", _session(Role.EMPLOYEE))
    assert [c.source for c in res.citations] == [Source.POLICIES]
    assert llm.rewrite_calls == 0


def test_rag_abstains_after_max_rewrites(tmp_path: Path) -> None:
    (tmp_path / "guides").mkdir(parents=True)
    (tmp_path / "guides/vpn.md").write_text(
        "---\ndoc_id: g-vpn\nroles: [employee]\n---\nUse SSO.",
        encoding="utf-8",
    )
    store = ChromaKBStore.from_kb_dir(tmp_path, FakeCollection(), lambda ts: [[0.1] for _ in ts])
    kb = AgenticKnowledgeBase(store=store, llm=ScriptedLLM(grades=[]), max_rewrites=2)

    res = kb.answer("nonexistent quantum printer", _session(Role.EMPLOYEE))
    assert res.known is False
    assert res.citations == []
    assert len(res.queries) == 3


def test_rag_role_filter_blocks_restricted_resolved_tickets(tmp_path: Path) -> None:
    (tmp_path / "resolved_tickets").mkdir(parents=True)
    (tmp_path / "resolved_tickets/payroll_export.md").write_text(
        "---\ndoc_id: rt-payroll\nroles: [manager, it_staff]\n---\n"
        "Resolved ticket: bulk payroll export approval and runbook.",
        encoding="utf-8",
    )
    store = ChromaKBStore.from_kb_dir(tmp_path, FakeCollection(), lambda ts: [[0.1] for _ in ts])
    llm = TopicScopedLLM(required_terms=("payroll", "export"))
    kb = AgenticKnowledgeBase(store=store, llm=llm, max_rewrites=2)

    emp_res = kb.answer("resolved ticket bulk payroll export", _session(Role.EMPLOYEE))
    assert emp_res.known is False
    assert emp_res.citations == []

    mgr_res = kb.answer("resolved ticket bulk payroll export", _session(Role.MANAGER))
    assert mgr_res.known is True
    assert all(Role.MANAGER in c.roles for c in mgr_res.citations)


def test_chroma_ephemeral_client_role_filter(tmp_path: Path) -> None:
    chromadb = pytest.importorskip("chromadb")

    (tmp_path / "guides").mkdir(parents=True)
    (tmp_path / "resolved_tickets").mkdir(parents=True)
    (tmp_path / "guides/vpn.md").write_text(
        "---\nroles: [employee, manager, it_staff]\n---\nConnect via SSO and MFA.",
        encoding="utf-8",
    )
    (tmp_path / "resolved_tickets/payroll.md").write_text(
        "---\nroles: [manager, it_staff]\n---\nBulk payroll export runbook.",
        encoding="utf-8",
    )

    client = chromadb.EphemeralClient()
    store = ChromaKBStore.from_kb_dir(
        kb_dir=tmp_path,
        client=client,
        embed_fn=lambda ts: [[1.0, 0.0, 0.0, 0.0] for _ in ts],
        collection_name="test_rbac_ephemeral",
    )

    emp_guides = store.search("vpn", role=Role.EMPLOYEE, source=Source.GUIDES, top_k=4)
    assert len(emp_guides) == 1
    assert set(emp_guides[0].roles) == {Role.EMPLOYEE, Role.MANAGER, Role.IT_STAFF}

    emp_tickets = store.search("payroll", source=Source.RESOLVED_TICKETS, role=Role.EMPLOYEE, top_k=4)
    assert emp_tickets == []

    mgr_tickets = store.search("payroll", source=Source.RESOLVED_TICKETS, role=Role.MANAGER, top_k=4)
    assert len(mgr_tickets) == 1
    assert mgr_tickets[0].document == "payroll.md"


@pytest.mark.parametrize("roles", ["roles: [manager, it_staff]", "roles:\n  - manager\n  - it_staff"])
def test_both_ways_of_writing_roles_are_read(tmp_path: Path, roles: str) -> None:
    (tmp_path / "guides").mkdir()
    (tmp_path / "guides/doc.md").write_text(f"---\ntitle: T\n{roles}\n---\nText.", encoding="utf-8")
    collection = FakeCollection()
    ChromaKBStore.from_kb_dir(tmp_path, collection, lambda ts: [[0.1] for _ in ts])
    [(text, meta)] = collection.records.values()
    assert text == "Text."
    assert meta["roles"] == ["it_staff", "manager"]


@pytest.mark.parametrize("roles", ["roles: [contractor]", "roles:", "roles: []"])
def test_unknown_or_empty_roles_stop_the_load(tmp_path: Path, roles: str) -> None:
    (tmp_path / "guides").mkdir()
    (tmp_path / "guides/doc.md").write_text(f"---\n{roles}\n---\nText.", encoding="utf-8")
    with pytest.raises(ValueError, match="doc.md"):
        ChromaKBStore.from_kb_dir(tmp_path, FakeCollection(), lambda ts: [[0.1] for _ in ts])


def test_removed_documents_leave_the_index(tmp_path: Path) -> None:
    (tmp_path / "guides").mkdir()
    for name in ("old.md", "new.md"):
        (tmp_path / "guides" / name).write_text("Text.", encoding="utf-8")
    collection = FakeCollection()
    ChromaKBStore.from_kb_dir(tmp_path, collection, lambda ts: [[0.1] for _ in ts])
    (tmp_path / "guides/old.md").unlink()
    ChromaKBStore.from_kb_dir(tmp_path, collection, lambda ts: [[0.1] for _ in ts])
    assert list(collection.records) == ["guides:new.md:0"]


def test_every_document_passes_the_retrieval_guardrail() -> None:
    collection = FakeCollection()
    ChromaKBStore.from_kb_dir(config.DATA / "kb", collection, lambda ts: [[0.1] for _ in ts])
    assert collection.records
    for text, meta in collection.records.values():
        roles = [Role(r) for r in meta["roles"]]
        citation = Citation(source=meta["source"], document=meta["document"], excerpt=text, roles=roles)
        assert not text.startswith("---"), meta["document"]
        assert guardrails.check_answer(RagAnswer(known=True, text=text, citations=[citation]), _session(roles[0])), \
            meta["document"]


# ---------- governance: the real A2A server and client, without a network port ----------

URL = "http://governance.test"


def governance_agent() -> A2AGovernanceAgent:
    return A2AGovernanceAgent(URL, httpx.ASGITransport(app=build_app(URL)))


def request_for(entitlement_id: str, user_id: str = "u021", justification: str = "Following up on customer renewals"):
    return AccessRequest(id="AR-1", ticket_id="T-1", user_id=user_id, entitlement_id=entitlement_id,
                         justification=justification, status=RequestStatus.PENDING_GOVERNANCE)


def test_agent_card_is_a2a_1_0() -> None:
    card = governance_agent().fetch_agent_card()
    assert [i["protocolVersion"] for i in card["supportedInterfaces"]] == ["1.0"]
    assert card["skills"][0]["id"] == "review-access-request"


@pytest.mark.parametrize("entitlement_id, user_id, verdict, reason", [
    ("crm-user", "u021", Verdict.APPROVED, "meets governance policy"),
    ("vpn-standard", "u021", Verdict.APPROVED, "meets governance policy"),
    ("github-developer", "u021", Verdict.REJECTED, "not eligible"),
    ("finance-reports-read", "u021", Verdict.REJECTED, "not eligible"),
    ("crm-user", "u999", Verdict.REJECTED, "not eligible"),
    ("made-up-access", "u021", Verdict.REJECTED, "Unknown entitlement"),
    ("prod-admin", "u001", Verdict.REJECTED, "Administrative"),
])
def test_governance_decisions_over_a2a(entitlement_id: str, user_id: str, verdict: Verdict, reason: str) -> None:
    decision = governance_agent().review(request_for(entitlement_id, user_id))
    assert decision.verdict == verdict
    assert reason in decision.reason


def test_governance_question_continues_the_same_task(monkeypatch) -> None:
    states = []
    original = A2AGovernanceAgent._decision
    monkeypatch.setattr(A2AGovernanceAgent, "_decision",
                        lambda self, request, task: states.append((task.id, task.status.state))
                        or original(self, request, task))
    agent, thin = governance_agent(), request_for("crm-user", justification="help")
    first = agent.review(thin)
    assert first.verdict == Verdict.NEEDS_INPUT and first.question
    assert agent.review(thin, extra="Renewing customer accounts until Friday.").verdict == Verdict.APPROVED
    states_seen = [agent_module.TaskState.Name(state) for _, state in states]
    assert states_seen == ["TASK_STATE_INPUT_REQUIRED", "TASK_STATE_COMPLETED"]
    assert states[0][0] == states[1][0]


def test_answer_still_works_after_the_service_restarts() -> None:
    agent, thin = governance_agent(), request_for("crm-user", justification="help")
    agent.review(thin)
    agent._transport = httpx.ASGITransport(app=build_app(URL))  # a new service that has forgotten the task
    assert agent.review(thin, extra="Renewing customer accounts until Friday.").verdict == Verdict.APPROVED


def test_governance_service_down_is_unavailable() -> None:
    with pytest.raises(Unavailable):
        A2AGovernanceAgent("http://127.0.0.1:9").review(request_for("crm-user"))


def test_an_entitlement_without_departments_is_open_to_nobody() -> None:
    nobody = Entitlement(id="x-tool", name="X", description="X", departments=[])
    assert evaluate_governance(request_for("x-tool"), nobody, "sales").verdict == Verdict.REJECTED
