"""Paths, limits and service addresses. Every value can be overridden by an environment variable."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

LLM_MODEL = os.getenv("HELPDESK_LLM_MODEL", "qwen3:8b")
EMBED_MODEL = os.getenv("HELPDESK_EMBED_MODEL", "nomic-embed-text")

TICKETING_MCP_URL = os.getenv("HELPDESK_TICKETING_URL", "http://127.0.0.1:8101/mcp")
IDENTITY_MCP_URL = os.getenv("HELPDESK_IDENTITY_URL", "http://127.0.0.1:8102/mcp")
GOVERNANCE_A2A_URL = os.getenv("HELPDESK_GOVERNANCE_URL", "http://127.0.0.1:8103")

MAX_TOOL_ATTEMPTS = 3   # MCP call attempts before the ticket is escalated
MAX_QUERY_REWRITES = 2  # RAG query rewrites before answering "I don't know"
MAX_QUESTIONS = 2       # governance questions to the requester before the ticket is escalated
MAX_TICKET_CHARS = 4000
RETRY_DELAY_SECONDS = float(os.getenv("HELPDESK_RETRY_DELAY", "0.5"))
LLM_TIMEOUT_SECONDS = 60
SESSION_HOURS = 8


def runtime_dir() -> Path:
    """Folder for the database, audit log and vector index, kept outside the repository.

    Read on each call so tests can redirect it.
    """
    path = Path(os.getenv("HELPDESK_RUNTIME", Path.home() / ".it-helpdesk"))
    path.mkdir(parents=True, exist_ok=True)
    return path
