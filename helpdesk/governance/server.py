from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from helpdesk.governance.service import AGENT_CARD, handle_a2a_task
from helpdesk.models import Entitlement

AGENT_CARD_PATH = "/.well-known/agent-card.json"


def build_agent_card(base_url: str) -> dict[str, Any]:
    card = dict(AGENT_CARD)
    card["url"] = base_url.rstrip("/")
    return card


def create_handler(
    entitlements_by_id: dict[str, Entitlement] | None = None,
    base_url: str | None = None,
):
    ents = entitlements_by_id or {}

    class GovernanceHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == AGENT_CARD_PATH:
                effective_base = base_url or f"http://{self.server.server_address[0]}:{self.server.server_address[1]}"
                self._send_json(200, build_agent_card(effective_base))
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            if path != "/a2a/tasks":
                self._send_json(404, {"error": "not_found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or "{}")
            result = handle_a2a_task(body, entitlements_by_id=ents)
            self._send_json(200, result)

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return GovernanceHandler


def try_build_a2a_sdk_app(entitlements_by_id: dict[str, Entitlement] | None = None):
    """Best-effort hook for `a2a-sdk` 1.x server components if installed."""
    try:
        from a2a.server.apps import A2AFastAPIApplication  # type: ignore[import-not-found]
    except Exception:
        return None
    return A2AFastAPIApplication


def serve(
    host: str = "127.0.0.1",
    port: int = 8090,
    entitlements_by_id: dict[str, Entitlement] | None = None,
) -> None:
    base_url = f"http://{host}:{port}"
    server = ThreadingHTTPServer((host, port), create_handler(entitlements_by_id, base_url=base_url))
    try:
        server.serve_forever()
    finally:
        server.server_close()
