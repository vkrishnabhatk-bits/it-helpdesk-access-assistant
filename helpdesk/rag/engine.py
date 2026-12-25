from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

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

    model: str = "qwen3:8b"
    base_url: str = "http://127.0.0.1:11434"
    timeout: float = 60.0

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
                "You are a strict retrieval relevance grader. "
                "Reply with ONLY YES if the excerpt directly helps answer the question, or NO otherwise."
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


@dataclass
class AgenticKnowledgeBase:
    """Implements `helpdesk.interfaces.KnowledgeBase`."""

    store: ChromaKBStore
    llm: RagLLM
    max_rewrites: int = 2
    top_k: int = 4

    def _search_source(
        self,
        question: str,
        source: Source,
        session: Session,
        queries: list[str],
    ) -> RagAnswer | None:
        current_query = queries[-1]

        for attempt in range(self.max_rewrites + 1):
            chunks = self.store.search(
                query=current_query,
                source=source,
                role=session.role,
                top_k=self.top_k,
            )

            try:
                graded = [c for c in chunks if c.roles and self.llm.grade(question, c)]
            except Unavailable:
                raise
            except Exception as exc:
                raise Unavailable(f"Chunk grading failed: {exc}") from exc

            if graded:
                try:
                    text = self.llm.answer(question, graded)
                except Unavailable:
                    raise
                except Exception as exc:
                    raise Unavailable(f"Answer synthesis failed: {exc}") from exc

                citations = [
                    Citation(
                        source=c.source,
                        document=c.document,
                        excerpt=c.excerpt[:240],
                        roles=list(c.roles),
                    )
                    for c in graded
                ]
                return RagAnswer(
                    known=True,
                    text=text,
                    citations=citations,
                    queries=list(queries),
                )

            if attempt < self.max_rewrites:
                try:
                    rewritten = self.llm.rewrite(question, current_query, attempt + 1).strip()
                except Unavailable:
                    raise
                except Exception as exc:
                    raise Unavailable(f"Query rewrite failed: {exc}") from exc

                if rewritten and rewritten != current_query:
                    current_query = rewritten
                    if current_query not in queries:
                        queries.append(current_query)

        return None

    def answer(self, question: str, session: Session) -> RagAnswer:
        primary = select_source(question)
        queries: list[str] = [question]

        for source in _fallback_sources(primary):
            result = self._search_source(
                question=question,
                source=source,
                session=session,
                queries=queries,
            )
            if result is not None:
                return result

        return RagAnswer(
            known=False,
            text="I don't know based on the knowledge base documents available to your role.",
            citations=[],
            queries=queries,
        )
