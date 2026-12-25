"""The governance agent as an A2A 1.0 service, built on the official `a2a-sdk`.

    GET  /.well-known/agent-card.json   the Agent Card
    POST /                              JSON-RPC (SendMessage, GetTask, ...)

Each review is an A2A task. A decision completes the task and is its artifact. When the policy needs a
better reason, the task stops in the input-required state and the reply continues the same task.
"""

from __future__ import annotations

import uvicorn
from a2a.helpers.proto_helpers import get_data_parts, new_data_part, new_task_from_user_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from a2a.utils.constants import PROTOCOL_VERSION_1_0, TransportProtocol
from pydantic import ValidationError
from starlette.applications import Starlette

from helpdesk import db
from helpdesk.governance.service import evaluate_governance
from helpdesk.models import AccessRequest, Verdict

JSON = "application/json"


def build_agent_card(base_url: str) -> AgentCard:
    return AgentCard(
        name="IT Access Governance Agent",
        description="Checks access requests against the access policy before a manager is asked to approve.",
        version="1.0.0",
        supported_interfaces=[AgentInterface(url=base_url.rstrip("/") + "/", protocol_binding=TransportProtocol.JSONRPC,
                                             protocol_version=PROTOCOL_VERSION_1_0)],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=[JSON],
        default_output_modes=[JSON],
        skills=[AgentSkill(
            id="review-access-request",
            name="Review access request",
            description="Returns approved or rejected with a reason, or asks for a better business reason.",
            tags=["access", "governance", "policy"],
            input_modes=[JSON],
            output_modes=[JSON],
        )],
    )


class GovernanceExecutor(AgentExecutor):
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task
        if task is None:
            task = new_task_from_user_message(context.message)
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)

        try:
            data = get_data_parts(context.message.parts)[0]
            request = AccessRequest.model_validate(data["request"])
        except (IndexError, KeyError, TypeError, ValidationError):
            await updater.failed(updater.new_agent_message([new_text_part("The message holds no valid access request.")]))
            return

        # The department is read from our own records, so the caller cannot claim another one.
        user = db.get_user(request.user_id)
        decision = evaluate_governance(request, db.entitlements().get(request.entitlement_id),
                                       user.department if user else None, data.get("extra"))
        part = new_data_part(decision.model_dump(mode="json"), media_type=JSON)
        if decision.verdict == Verdict.NEEDS_INPUT:
            await updater.requires_input(updater.new_agent_message([part]))
        else:
            await updater.add_artifact([part], name="governance-decision")
            await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        await TaskUpdater(event_queue, context.task_id, context.context_id).cancel()


def build_app(base_url: str) -> Starlette:
    card = build_agent_card(base_url)
    handler = DefaultRequestHandler(agent_executor=GovernanceExecutor(), task_store=InMemoryTaskStore(),
                                    agent_card=card)
    return Starlette(routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")])


def serve(host: str, port: int) -> None:
    uvicorn.run(build_app(f"http://{host}:{port}"), host=host, port=port, log_level="warning")
