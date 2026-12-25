from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from helpdesk import config
from helpdesk.interfaces import Unavailable
from helpdesk.models import Role, Source


@dataclass(frozen=True)
class Chunk:
    source: Source
    document: str
    excerpt: str
    roles: list[Role]
    score: float = 0.0


def ollama_embed_fn(
    model: str = config.EMBED_MODEL,
    base_url: str = "http://127.0.0.1:11434",
    timeout: float = 30.0,
):
    """Return an embedding callable compatible with ChromaKBStore using Ollama."""
    endpoint = base_url.rstrip("/") + "/api/embed"

    def _embed(texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = json.dumps({"model": model, "input": texts}).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise Unavailable(f"Ollama embedding failed: {exc}") from exc

        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise Unavailable(f"Unexpected Ollama embedding response: {data!r}")
        return embeddings

    return _embed


def _parse_doc(path: Path, default_roles: list[Role]) -> tuple[list[Role], str]:
    """Split a document into the roles that may read it and its text.

    `roles` may be written as [a, b] or as a list with one "- a" per line. An unknown or empty role list
    is an error: guessing could show a restricted document to everyone.
    """
    raw = path.read_text(encoding="utf-8")
    parts = raw.split("---", 2) if raw.startswith("---") else []
    if len(parts) != 3:
        return list(default_roles), raw.strip()
    body = parts[2].strip()
    lines = [line.strip() for line in parts[1].splitlines()]
    start = next((i for i, line in enumerate(lines) if line.startswith("roles:")), None)
    if start is None:
        return list(default_roles), body

    names = lines[start].split(":", 1)[1].strip().strip("[]").split(",")
    for line in lines[start + 1:]:
        if not line.startswith("- "):
            break
        names.append(line[2:])
    names = [name.strip().strip("'\"").lower() for name in names if name.strip()]
    try:
        roles = [Role(name) for name in names]
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}. Use only {[r.value for r in Role]}.") from exc
    if not roles:
        raise ValueError(f"{path.name}: `roles` is empty.")
    return roles, body


def _chunk_text(text: str, chunk_size: int = 600, overlap: int = 80) -> list[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]
    step = max(1, chunk_size - overlap)
    pieces: list[str] = []
    for start in range(0, len(cleaned), step):
        piece = cleaned[start : start + chunk_size].strip()
        if piece:
            pieces.append(piece)
        if start + chunk_size >= len(cleaned):
            break
    return pieces


class ChromaKBStore:
    """Chroma-backed KB store with pre-search source and RBAC role filtering."""

    def __init__(self, collection: Any, embed_fn: Any) -> None:
        self._collection = collection
        self._embed_fn = embed_fn

    @classmethod
    def from_kb_dir(
        cls,
        kb_dir: Path,
        client: Any,
        embed_fn: Any,
        collection_name: str = "helpdesk_kb",
        chunk_size: int = 600,
        overlap: int = 80,
    ) -> "ChromaKBStore":
        try:
            collection = client.get_or_create_collection(name=collection_name)
        except Unavailable:
            raise
        except Exception as exc:
            raise Unavailable(f"Failed to open Chroma collection '{collection_name}': {exc}") from exc

        default_role_map: dict[Source, list[Role]] = {
            Source.POLICIES: [Role.EMPLOYEE, Role.MANAGER, Role.IT_STAFF],
            Source.GUIDES: [Role.EMPLOYEE, Role.MANAGER, Role.IT_STAFF],
            Source.RESOLVED_TICKETS: [Role.MANAGER, Role.IT_STAFF],
        }

        ids: list[str] = []
        docs: list[str] = []
        metadatas: list[dict[str, Any]] = []

        for source in Source:
            src_dir = kb_dir / source.value
            if not src_dir.exists():
                continue
            for path in sorted(src_dir.glob("*.md")):
                if path.name.lower() == "readme.md":
                    continue
                roles, body = _parse_doc(path, default_role_map[source])
                role_set = sorted({r.value for r in roles})
                pieces = _chunk_text(body, chunk_size=chunk_size, overlap=overlap)
                for idx, piece in enumerate(pieces):
                    ids.append(f"{source.value}:{path.name}:{idx}")
                    docs.append(piece)
                    metadatas.append(
                        {
                            "source": source.value,
                            "document": path.name,
                            "roles": role_set,
                        }
                    )

        if ids:
            embeddings = embed_fn(docs)
            try:
                collection.upsert(
                    ids=ids,
                    documents=docs,
                    embeddings=embeddings,
                    metadatas=metadatas,
                )
                # Drop chunks of documents that were removed or shortened since the last run.
                stale = sorted(set(collection.get(include=[])["ids"]) - set(ids))
                if stale:
                    collection.delete(ids=stale)
            except Unavailable:
                raise
            except Exception as exc:
                raise Unavailable(f"Failed to upsert KB chunks into Chroma: {exc}") from exc

        return cls(collection=collection, embed_fn=embed_fn)

    def search(
        self,
        query: str,
        source: Source,
        role: Role,
        top_k: int = 4,
    ) -> list[Chunk]:
        embeddings = self._embed_fn([query])
        if not embeddings:
            raise Unavailable("Embedding function returned no vector for query.")
        q_emb = embeddings[0]

        # Pre-search metadata filter restricts both source bucket and caller role.
        where_filter: dict[str, Any] = {
            "$and": [
                {"source": source.value},
                {"roles": {"$contains": role.value}},
            ]
        }

        try:
            res = self._collection.query(
                query_embeddings=[q_emb],
                n_results=top_k,
                where=where_filter,
                include=["documents", "metadatas", "distances"],
            )
        except Unavailable:
            raise
        except Exception as exc:
            raise Unavailable(f"Chroma query failed: {exc}") from exc

        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]

        chunks: list[Chunk] = []
        for text, meta, dist in zip(docs, metas, dists):
            meta = meta or {}
            raw_roles = meta.get("roles", [])
            if isinstance(raw_roles, str):
                raw_roles = [item.strip() for item in raw_roles.split(",") if item.strip()]
            roles = [Role(str(r).strip()) for r in raw_roles if str(r).strip()]
            if role not in roles:
                continue
            distance = float(dist) if dist is not None else 0.0
            score = 1.0 / (1.0 + max(0.0, distance))
            chunks.append(
                Chunk(
                    source=Source(str(meta.get("source", source.value))),
                    document=str(meta.get("document", "unknown.md")),
                    excerpt=str(text),
                    roles=roles,
                    score=score,
                )
            )
        return chunks
