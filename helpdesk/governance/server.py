# helpdesk/governance/server.py
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from helpdesk.governance.service import AGENT_CARD, handle_a2a_task
from helpdesk.models import Entitlement


def create_handler(entitlements_by_id: dict[str, Entitlement] | None = None):
    ents = entitlements_by_id or {}

    class GovernanceHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/.well-known/agent.json":
                self._send_json(200, AGENT_CARD)
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            if self.path != "/a2a/tasks":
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


def serve(host: str = "127.0.0.1", port: int = 8090) -> None:
    server = ThreadingHTTPServer((host, port), create_handler())
    try:
        server.serve_forever()
    finally:
        server.server_close()
