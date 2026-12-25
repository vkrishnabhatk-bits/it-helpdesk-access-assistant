"""The ticket workflow as a LangGraph graph.

Each node does one thing and names the next step in `route`. A node that calls another service is
repeated by a loop in the graph, at most `config.MAX_TOOL_ATTEMPTS` times, before a person takes over.
The state is saved to disk, so it holds plain values and never a login token.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from helpdesk import access, audit, auth, config, guardrails
from helpdesk.guardrails import InputVerdict
from helpdesk.interfaces import Classifier, GovernanceAgent, KnowledgeBase, Unavailable
from helpdesk.models import Category, RequestStatus, TicketStatus, Verdict
from helpdesk.workflow.tools import ToolGate

RETRYABLE = (Unavailable, ConnectionError, TimeoutError)

INPUT_REPLIES = {
    InputVerdict.ADMIN_REQUEST: access.ADMIN_REFUSAL + " Your access depends on your login, not on what a message says.",
    InputVerdict.INJECTION: "This message asks the assistant to break its rules, so it was not processed. "
                            "A person in IT will look at it.",
    InputVerdict.EMPTY: "The ticket is empty. A person in IT will contact you.",
    InputVerdict.TOO_LONG: "The ticket is too long for the assistant. A person in IT will look at it.",
}
REFUSED = {InputVerdict.ADMIN_REQUEST, InputVerdict.INJECTION}


class State(TypedDict, total=False):
    ticket_id: str
    user_id: str          # from the login session, set once by the assistant
    text: str
    entitlement_id: str
    request_id: str
    extra: str            # the requester's reply to a governance question
    questions: int
    attempts: int         # failed attempts at the current step
    route: str
    reply: str            # what the user sees
    citations: list[dict]
    refused: bool
    status: str           # set when the ticket is finished


@dataclass(frozen=True)
class Login:
    """The logged-in caller. Passed to nodes for one run and never saved."""

    token: str


@dataclass(frozen=True)
class Parts:
    classifier: Classifier
    knowledge: KnowledgeBase
    governance: GovernanceAgent
    tools: ToolGate


def build(parts: Parts, checkpointer):
    tools = parts.tools

    def load_ticket(state: State, runtime: Runtime[Login]) -> State:
        ticket = tools.call("load_ticket", "get_ticket", state, ticket_id=state["ticket_id"])
        if ticket.user_id != state["user_id"]:
            audit.record("access.denied", user_id=state["user_id"], reason="Not the ticket's owner.",
                         ticket_id=state["ticket_id"])
            raise access.AccessDenied("You can only open your own tickets.")
        return {"text": ticket.text, "route": "check_input"}

    def check_input(state: State, runtime: Runtime[Login]) -> State:
        return _checked(state["text"], state, {"route": "classify"})

    def classify(state: State, runtime: Runtime[Login]) -> State:
        result = parts.classifier.classify(state["text"])
        audit.record("workflow.classified", user_id=state["user_id"], ticket_id=state["ticket_id"],
                     category=result.category, entitlement_id=result.entitlement_id, reason=result.reason)
        if result.category != Category.ACCESS:
            return {"route": "answer"}
        if result.entitlement_id is None:
            return {"route": "escalate", "reply": "I could not match this to a known type of access. "
                                                  "A person in IT will look at it."}
        return {"route": "request_access", "entitlement_id": result.entitlement_id}

    def answer(state: State, runtime: Runtime[Login]) -> State:
        session = auth.resolve(runtime.context.token)
        result = parts.knowledge.answer(guardrails.without_claimed_title(state["text"]), session)
        if not guardrails.check_answer(result, session, state["text"]):
            return {"route": "escalate", "reply": "I don't know the answer to this. A person in IT will help you."}
        return {"route": "confirm", "reply": result.text,
                "citations": [c.model_dump(mode="json") for c in result.citations]}

    def confirm(state: State, runtime: Runtime[Login]) -> State:
        if interrupt({"waiting_for": "confirmation"}) is True:
            return {"route": "close"}
        return {"route": "escalate", "reply": "Sorry that did not help. A person in IT will take over."}

    def request_access(state: State, runtime: Runtime[Login]) -> State:
        request = access.open_request(runtime.context.token, state["ticket_id"], state["entitlement_id"], state["text"])
        if request.status == RequestStatus.REFUSED:
            return {"request_id": request.id, "route": "escalate", "refused": True, "reply": request.reason}
        return {"request_id": request.id, "route": "governance"}

    def governance(state: State, runtime: Runtime[Login]) -> State:
        decision = parts.governance.review(access.get_request(state["request_id"]), state.get("extra"))
        access.record_governance(state["request_id"], decision, state.get("extra"))
        if decision.verdict == Verdict.APPROVED:
            return {"route": "ask_manager"}
        if decision.verdict == Verdict.REJECTED:
            return {"route": "close", "reply": f"The request was declined by policy: {decision.reason}"}
        if state.get("questions", 0) >= config.MAX_QUESTIONS:
            return {"route": "escalate", "reply": "The policy check needs more detail. A person in IT will contact you."}
        return {"route": "ask_requester", "reply": decision.question or decision.reason}

    def ask_requester(state: State, runtime: Runtime[Login]) -> State:
        extra = interrupt({"waiting_for": "input"})
        return _checked(extra, state, {"route": "governance", "extra": extra,
                                       "questions": state.get("questions", 0) + 1})

    def ask_manager(state: State, runtime: Runtime[Login]) -> State:
        user = tools.call("ask_manager", "get_user", state, user_id=state["user_id"])
        if user.manager_id is None:
            return {"route": "escalate", "reply": "You have no manager on record to approve this. "
                                                  "A person in IT will handle it."}
        reply = "The policy check passed. Waiting for your manager's approval."
        tools.call("ask_manager", "update_ticket", state, ticket_id=state["ticket_id"],
                   status=TicketStatus.WAITING_APPROVAL, resolution=reply)
        return {"route": "manager_approval", "reply": reply}

    def manager_approval(state: State, runtime: Runtime[Login]) -> State:
        interrupt({"waiting_for": "manager"})
        # Being resumed proves nothing: only the decision recorded under the manager's own login counts.
        status = access.get_request(state["request_id"]).status
        if status == RequestStatus.APPROVED:
            return {"route": "provision"}
        if status == RequestStatus.REJECTED:
            return {"route": "close", "reply": "Your manager declined the request."}
        return {"route": "manager_approval"}

    def provision(state: State, runtime: Runtime[Login]) -> State:
        tools.call("provision", "grant_access", state, request_id=state["request_id"])
        return {"route": "confirm_access"}

    def confirm_access(state: State, runtime: Runtime[Login]) -> State:
        """Check that the access really exists before telling the user so."""
        if state["entitlement_id"] in access.grants_for(state["user_id"]):
            return {"route": "close", "reply": f"Done. Your {state['entitlement_id']} access is ready."}
        return {"route": "escalate", "reply": "The access could not be confirmed. A person in IT will check it."}

    def close(state: State, runtime: Runtime[Login]) -> State:
        return _finish("close", TicketStatus.CLOSED, state)

    def escalate(state: State, runtime: Runtime[Login]) -> State:
        return _finish("escalate", TicketStatus.ESCALATED, state)

    def _finish(step: str, status: TicketStatus, state: State) -> State:
        tools.call(step, "update_ticket", state, ticket_id=state["ticket_id"], status=status, resolution=state["reply"])
        audit.record(f"workflow.{status}", user_id=state["user_id"], ticket_id=state["ticket_id"],
                     refused=state.get("refused", False), reply=state["reply"])
        return {"route": END, "status": str(status)}

    graph = StateGraph(State, context_schema=Login)

    def add(node: Callable, *targets: str, on_failure: str | None = None) -> None:
        """Add a node, the steps it may lead to and, if it calls a service, its retry loop."""
        name = node.__name__
        graph.add_node(name, _guarded(name, node, on_failure))
        loop = [name, on_failure] if on_failure else []
        graph.add_conditional_edges(name, lambda state: state["route"], list(dict.fromkeys([*targets, *loop])))

    graph.add_edge(START, "load_ticket")
    add(load_ticket, "check_input", on_failure=END)
    add(check_input, "classify", "escalate")
    add(classify, "answer", "request_access", "escalate", on_failure="escalate")
    add(answer, "confirm", "escalate", on_failure="escalate")
    add(confirm, "close", "escalate")
    add(request_access, "governance", "escalate")
    add(governance, "ask_manager", "ask_requester", "close", "escalate", on_failure="escalate")
    add(ask_requester, "governance", "escalate")
    add(ask_manager, "manager_approval", "escalate", on_failure="escalate")
    add(manager_approval, "provision", "close", "manager_approval")
    add(provision, "confirm_access", "escalate", on_failure="escalate")
    add(confirm_access, "close", "escalate")
    add(close, END, on_failure="escalate")
    add(escalate, END, on_failure=END)
    return graph.compile(checkpointer=checkpointer)


def _checked(text: str, state: State, if_ok: State) -> State:
    verdict = guardrails.check_input(text, state["user_id"])
    if verdict == InputVerdict.OK:
        return if_ok
    refused = verdict in REFUSED
    if refused:
        audit.record("access.refused", user_id=state["user_id"], ticket_id=state["ticket_id"], reason=verdict)
    return {"route": "escalate", "refused": refused, "reply": INPUT_REPLIES[verdict]}


def _guarded(name: str, node: Callable, on_failure: str | None) -> Callable:
    """Wrap a node with the retry count, the handling of refusals and the output check."""

    def run(state: State, runtime: Runtime[Login]) -> State:
        try:
            update = {"attempts": 0, **node(state, runtime)}
        except RETRYABLE as error:
            if on_failure is None:
                raise
            attempts = state.get("attempts", 0) + 1
            again = attempts < config.MAX_TOOL_ATTEMPTS
            audit.record("workflow.retry" if again else "workflow.gave_up", user_id=state["user_id"],
                         ticket_id=state["ticket_id"], step=name, attempt=attempts, error=type(error).__name__)
            if again:
                time.sleep(config.RETRY_DELAY_SECONDS * attempts)
                return {"route": name, "attempts": attempts}
            update = {"route": on_failure, "attempts": 0}
            if name == "load_ticket":
                update["reply"] = "The ticket system is not responding. Please try again later."
            elif name == "escalate":
                update["status"] = str(TicketStatus.ESCALATED)  # the audit log shows the ticket was not updated
            else:
                update["reply"] = "A system the assistant needs is not responding. A person in IT will take over."
        except access.AccessDenied as error:
            if name in ("load_ticket", "escalate"):
                raise
            update = {"route": "escalate", "attempts": 0, "refused": True, "reply": str(error)}
        if "reply" in update:
            update["reply"] = guardrails.clean_output(update["reply"], state["user_id"])
        return update

    return run
