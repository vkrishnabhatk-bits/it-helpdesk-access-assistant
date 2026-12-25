from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from helpdesk import config
from helpdesk.interfaces import Unavailable
from helpdesk.models import Citation, RagAnswer, Session, Source
from helpdesk.rag.store import Chunk, ChromaKBStore


class RagLLM(Protocol):
    def grade(self, question: str, chunk: Chunk) -> bool: ...
    def rewrite(self, question: str, previous_query: str, attempt: int) -> str: ...
    def answer(self, question: str, chunks: list[Chunk]) -> str: ...


@dataclass
class OllamaRagLLM:
    """Ollama-backed grader, query rewriter, and grounded synthesizer (`qwen3:8b`)."""

    model: str = config.LLM_MODEL
    base_url: str = "http://127.0.0.1:11434"
    timeout: float = config.LLM_TIMEOUT_SECONDS

    def _chat(self, system: str, user: str) -> str:
        endpoint = self.base_url.rstrip("/") + "/api/chat"
        payload = json.dumps(
            {
                "model": self.model,
                "stream": False,
                "think": False,
                "options": {"temperature": 0},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise Unavailable(f"Ollama chat failed: {exc}") from exc

        message = data.get("message") or {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise Unavailable(f"Empty Ollama chat response: {data!r}")
        return content.strip()

    def grade(self, question: str, chunk: Chunk) -> bool:
        verdict = self._chat(
            system=(
                "You check whether a document excerpt helps answer an IT helpdesk question. "
                "Reply YES if any part of the excerpt answers the question or fixes the problem. "
                "A rule that forbids or limits what is asked is an answer, so reply YES. "
                "Reply NO if the excerpt is only about a similar topic. Reply with ONLY YES or NO."
            ),
            user=f"Question: {question}\nDocument: {chunk.document}\nExcerpt: {chunk.excerpt}",
        ).upper()
        if verdict.startswith("YES"):
            return True
        if verdict.startswith("NO"):
            return False
        raise Unavailable(f"Unparseable grader output: {verdict!r}")

    def rewrite(self, question: str, previous_query: str, attempt: int) -> str:
        rewritten = self._chat(
            system=(
                "Rewrite the search query using concise IT helpdesk keywords to improve retrieval. "
                "Return ONLY the rewritten query text."
            ),
            user=(
                f"Original question: {question}\n"
                f"Previous query: {previous_query}\n"
                f"Rewrite attempt: {attempt}"
            ),
        )
        return " ".join(rewritten.splitlines()).strip()

    def answer(self, question: str, chunks: list[Chunk]) -> str:
        context = "\n\n".join(
            f"[{idx + 1}] ({c.source.value}/{c.document}) {c.excerpt}"
            for idx, c in enumerate(chunks)
        )
        return self._chat(
            system=(
                "Answer the user's question using ONLY the provided excerpts. "
                "Reference bracketed sources like [1]. Do not invent policies or procedures."
            ),
            user=f"Question: {question}\n\nExcerpts:\n{context}",
        )


def select_source(question: str) -> Source:
    q = question.lower()
    if any(
        token in q
        for token in (
            "policy",
            "policies",
            "compliance",
            "retention",
            "eligibility",
            "confidential",
            "prohibited",
            "allowed",
        )
    ):
        return Source.POLICIES
    if any(
        token in q
        for token in (
            "ticket",
            "incident",
            "inc-",
            "resolved",
            "past issue",
            "history",
            "root cause",
        )
    ):
        return Source.RESOLVED_TICKETS
    return Source.GUIDES


def _fallback_sources(primary: Source) -> list[Source]:
    order = [Source.GUIDES, Source.POLICIES, Source.RESOLVED_TICKETS]
    return [primary] + [s for s in order if s != primary]


def _attempt(step: str, fn: Any, *args: Any) -> Any:
    """Call the model. Any failure becomes `Unavailable`, which the workflow retries."""
    try:
        return fn(*args)
    except Unavailable:
        raise
    except Exception as exc:
        raise Unavailable(f"{step} failed: {exc}") from exc


@dataclass
class AgenticKnowledgeBase:
    """Implements `helpdesk.interfaces.KnowledgeBase`.

    Tries the likeliest source first, then the others. Only when none of them has a relevant document is
    the query rewritten, at most `max_rewrites` times, before the answer is "I don't know".
    """

    store: ChromaKBStore
    llm: RagLLM
    max_rewrites: int = config.MAX_QUERY_REWRITES
    top_k: int = 4

    def answer(self, question: str, session: Session) -> RagAnswer:
        sources = _fallback_sources(select_source(question))
        queries = [question]
        graded: set[tuple[str, str]] = set()  # a chunk found again by a rewritten query gets the same grade

        for attempt in range(self.max_rewrites + 1):
            for source in sources:
                found = self.store.search(query=queries[-1], source=source, role=session.role, top_k=self.top_k)
                new = [c for c in found if c.roles and (c.document, c.excerpt) not in graded]
                graded.update((c.document, c.excerpt) for c in new)
                relevant = [c for c in new if _attempt("Chunk grading", self.llm.grade, question, c)]
                if relevant:
                    return self._cited_answer(question, relevant, queries)
            if attempt < self.max_rewrites:
                rewritten = _attempt("Query rewrite", self.llm.rewrite, question, queries[-1], attempt + 1).strip()
                if not rewritten or rewritten in queries:
                    break  # the same query would find the same documents
                queries.append(rewritten)

        return RagAnswer(
            known=False,
            text="I don't know based on the knowledge base documents available to your role.",
            queries=queries,
        )

    def _cited_answer(self, question: str, chunks: list[Chunk], queries: list[str]) -> RagAnswer:
        text = _attempt("Answer synthesis", self.llm.answer, question, chunks)
        citations = [Citation(source=c.source, document=c.document, excerpt=c.excerpt[:240], roles=list(c.roles))
                     for c in chunks]
        return RagAnswer(known=True, text=text, citations=citations, queries=queries)
