from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urljoin

from helpdesk.interfaces import Unavailable
from helpdesk.models import AccessRequest, GovernanceDecision


class A2ATransport(Protocol):
    def get_json(self, url: str) -> dict: ...
    def post_json(self, url: str, payload: dict) -> dict: ...


@dataclass
class UrllibA2ATransport:
    """Default HTTP transport for calling the standalone A2A 1.0 governance service."""

    timeout: float = 15.0

    def get_json(self, url: str) -> dict:
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise Unavailable(f"A2A GET failed for {url}: {exc}") from exc

    def post_json(self, url: str, payload: dict) -> dict:
        raw = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise Unavailable(f"A2A POST failed for {url}: {exc}") from exc


@dataclass
class A2AGovernanceAgent:
    """Implements `helpdesk.interfaces.GovernanceAgent` via an A2A 1.0 task service."""

    base_url: str
    transport: A2ATransport | None = None
    agent_card: dict | None = None

    def _client(self) -> A2ATransport:
        if self.transport is None:
            self.transport = UrllibA2ATransport()
        return self.transport

    def fetch_agent_card(self) -> dict:
        if self.agent_card is None:
            url = urljoin(self.base_url.rstrip("/") + "/", ".well-known/agent.json")
            card = self._client().get_json(url)
            if not str(card.get("protocolVersion", "")).startswith("1."):
                raise Unavailable(f"Unsupported A2A Agent Card protocolVersion: {card!r}")
            self.agent_card = card
        return self.agent_card

    def review(self, request: AccessRequest, extra: str | None = None) -> GovernanceDecision:
        self.fetch_agent_card()
        url = urljoin(self.base_url.rstrip("/") + "/", "a2a/tasks")
        payload = {
            "protocolVersion": "1.0",
            "method": "tasks/send",
            "params": {
                "message": {
                    "role": "user",
                    "parts": [
                        {
                            "type": "data",
                            "data": {
                                "request": request.model_dump(mode="json"),
                                "extra": extra,
                            },
                        }
                    ],
                }
            },
        }
        response = self._client().post_json(url, payload)
        try:
            return GovernanceDecision.model_validate(response["decision"])
        except Exception as exc:
            raise Unavailable(f"Malformed A2A governance response: {response!r}") from exc
