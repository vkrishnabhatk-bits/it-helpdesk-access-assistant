"""Agentic RAG. Owner: Mopuri Nagaraju.

Implement `helpdesk.interfaces.KnowledgeBase`. Filter by `Session.role` BEFORE searching.
"""
from helpdesk.rag.engine import AgenticKnowledgeBase, select_source
from helpdesk.rag.store import Chunk, ChromaKBStore

__all__ = ["AgenticKnowledgeBase", "ChromaKBStore", "Chunk", "select_source"]
