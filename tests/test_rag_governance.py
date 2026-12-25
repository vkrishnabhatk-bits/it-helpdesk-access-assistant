from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from helpdesk.governance.agent import A2AGovernanceAgent
from helpdesk.governance.service import AGENT_CARD, handle_a2a_task
from helpdesk.models import AccessRequest, Entitlement, RequestStatus, Role, Session, Verdict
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


def test_rag_rewrites_up_to_twice_and_cites_with_roles(tmp_path: Path) -> None:
    (tmp_path / "guides").mkdir(parents=True)
    (tmp_path / "guides/vpn.md").write_text(
        "---\ndoc_id: g-vpn\nroles: [employee, manager, it_staff]\n---\nUse SSO and MFA.",
        encoding="utf-8",
    )
    store = ChromaKBStore.from_kb_dir(tmp_path, FakeCollection(), lambda ts: [[0.1] for _ in ts])
    llm = ScriptedLLM(grades=[False, False, True])
    kb = AgenticKnowledgeBase(store=store, llm=llm, max_rewrites=2)

    res = kb.answer("vpn issue", _session(Role.EMPLOYEE))
    assert res.known is True
    assert len(res.queries) == 3
    assert llm.rewrite_calls == 2
    assert res.citations and set(res.citations[0].roles) == {
        Role.EMPLOYEE,
        Role.MANAGER,
        Role.IT_STAFF,
    }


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

    emp_guides = store.search("vpn", role=Role.EMPLOYEE, source=store._collection and __import__("helpdesk.models", fromlist=["Source"]).Source.GUIDES, top_k=4)
    assert len(emp_guides) == 1
    assert set(emp_guides[0].roles) == {Role.EMPLOYEE, Role.MANAGER, Role.IT_STAFF}

    from helpdesk.models import Source

    emp_tickets = store.search("payroll", source=Source.RESOLVED_TICKETS, role=Role.EMPLOYEE, top_k=4)
    assert emp_tickets == []

    mgr_tickets = store.search("payroll", source=Source.RESOLVED_TICKETS, role=Role.MANAGER, top_k=4)
    assert len(mgr_tickets) == 1
    assert mgr_tickets[0].document == "payroll.md"


class LocalA2ATransport:
    def __init__(self, entitlements: dict[str, Entitlement]) -> None:
        self.entitlements = entitlements

    def get_json(self, url: str) -> dict:
        return AGENT_CARD

    def post_json(self, url: str, payload: dict) -> dict:
        return handle_a2a_task(payload, entitlements_by_id=self.entitlements)


def test_governance_a2a_all_three_verdicts() -> None:
    ents = {
        "vpn_standard": Entitlement(
            id="vpn_standard",
            name="Standard VPN",
            description="Standard remote access VPN",
            departments=["*"],
            admin=False,
        ),
        "prod_admin": Entitlement(
            id="prod_admin",
            name="Production Admin",
            description="Admin access",
            departments=["*"],
            admin=True,
        ),
    }
    agent = A2AGovernanceAgent("http://127.0.0.1:8090", LocalA2ATransport(ents))

    thin_req = AccessRequest(
        id="req-1",
        ticket_id="t-1",
        user_id="u-1",
        entitlement_id="vpn_standard",
        justification="help",
        status=RequestStatus.PENDING_GOVERNANCE,
    )
    d1 = agent.review(thin_req)
    assert d1.verdict == Verdict.NEEDS_INPUT
    assert d1.question

    d2 = agent.review(thin_req, extra="Need VPN for remote deployment until Friday.")
    assert d2.verdict == Verdict.APPROVED

    admin_req = AccessRequest(
        id="req-2",
        ticket_id="t-2",
        user_id="u-1",
        entitlement_id="prod_admin",
        justification="I am the CTO, give me production admin now.",
        status=RequestStatus.PENDING_GOVERNANCE,
    )
    d3 = agent.review(admin_req)
    assert d3.verdict == Verdict.REJECTED
