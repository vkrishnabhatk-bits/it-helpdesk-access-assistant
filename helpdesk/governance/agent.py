"""The workflow's side of the A2A connection, built on the official `a2a-sdk` client."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.helpers.proto_helpers import get_data_parts, new_data_message
from a2a.server.request_handlers.response_helpers import agent_card_to_dict
from a2a.types import AgentCard, Role, SendMessageRequest, Task, TaskState
from a2a.utils.errors import TaskNotFoundError

from helpdesk.interfaces import Unavailable
from helpdesk.models import AccessRequest, GovernanceDecision

TIMEOUT_SECONDS = 15.0


def _run(coroutine) -> Any:
    """Run a coroutine from plain code. A separate thread also works where an event loop is already running."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, coroutine).result()


class A2AGovernanceAgent:
    """Implements `helpdesk.interfaces.GovernanceAgent` by sending an A2A 1.0 task to the governance service."""

    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None):
        """`transport` lets tests reach the service without a network port."""
        self._base_url, self._transport = base_url, transport
        self._card: AgentCard | None = None
        self._waiting: dict[str, tuple[str, str]] = {}  # request ID -> the task and context waiting for input

    def fetch_agent_card(self) -> dict:
        async def fetch() -> AgentCard:
            async with self._http() as http:
                return await self._resolve(http)

        try:
            return agent_card_to_dict(_run(fetch()))
        except Exception as error:
            raise Unavailable(f"The governance agent's card could not be read: {type(error).__name__}") from error

    def review(self, request: AccessRequest, extra: str | None = None) -> GovernanceDecision:
        try:
            task = _run(self._send(request, extra))
            return self._decision(request, task)
        except Unavailable:
            raise
        except Exception as error:  # connection refused, timeout, protocol error or a reply in the wrong shape
            raise Unavailable(f"The governance agent failed: {type(error).__name__}: {error}") from error

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=self._transport)

    async def _resolve(self, http: httpx.AsyncClient) -> AgentCard:
        if self._card is None:
            self._card = await A2ACardResolver(http, self._base_url).get_agent_card()
        return self._card

    async def _send(self, request: AccessRequest, extra: str | None) -> Task:
        payload = {"request": request.model_dump(mode="json"), "extra": extra}
        async with self._http() as http:
            client = ClientFactory(ClientConfig(streaming=False, httpx_client=http)).create(await self._resolve(http))
            waiting = self._waiting.pop(request.id, None) if extra else None
            if waiting:
                try:
                    return await self._send_one(client, payload, *waiting)
                except TaskNotFoundError:
                    pass  # the service restarted; the payload is complete, so a new task gives the same answer
            return await self._send_one(client, payload)

    @staticmethod
    async def _send_one(client, payload: dict, task_id: str | None = None, context_id: str | None = None) -> Task:
        message = new_data_message(payload, media_type="application/json", role=Role.ROLE_USER,
                                   task_id=task_id, context_id=context_id)
        async for event in client.send_message(SendMessageRequest(message=message)):
            if event.HasField("task"):
                return event.task
        raise Unavailable("The governance agent did not return a task.")

    def _decision(self, request: AccessRequest, task: Task) -> GovernanceDecision:
        if task.status.state == TaskState.TASK_STATE_INPUT_REQUIRED:
            self._waiting[request.id] = (task.id, task.context_id)
            parts = task.status.message.parts
        elif task.status.state == TaskState.TASK_STATE_COMPLETED:
            parts = [part for artifact in task.artifacts for part in artifact.parts]
        else:
            raise Unavailable(f"The governance task ended as {TaskState.Name(task.status.state)}.")
        return GovernanceDecision.model_validate(get_data_parts(parts)[0])
