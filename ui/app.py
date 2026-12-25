"""Streamlit app: login, help chat, my tickets, manager approvals and the audit log. Owner: D Asritha.

Run from the repository root:  streamlit run ui/app.py

Who you are comes only from the login form. Every action passes the login token to the workflow, which
rereads the user and role from the database; nothing typed in the chat can change them.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

from helpdesk import access, audit, auth, config, db  # noqa: E402
from helpdesk.seed import DEMO_PASSWORD, seed  # noqa: E402
from helpdesk.workflow import NotWaiting, Outcome  # noqa: E402
from helpdesk.models import Role, TicketStatus  # noqa: E402
from ui import parts  # noqa: E402

STATUS_ICONS = {TicketStatus.OPEN: "🟡", TicketStatus.WAITING_APPROVAL: "⏳", TicketStatus.ESCALATED: "🧑‍💻",
                TicketStatus.CLOSED: "✅"}


@st.cache_resource(show_spinner="Starting the assistant...")
def load_parts(mode: str, runtime: str) -> parts.Parts:
    """One assistant per mode and data folder, shared by every browser tab."""
    if not (Path(runtime) / "helpdesk.db").exists():
        seed()
    return parts.build(mode)


def assistant():
    return load_parts(parts.mode(), str(config.runtime_dir())).assistant


def session():
    """The logged-in user, or None. Rechecked against the database on every page run."""
    token = st.session_state.get("token")
    if not token:
        return None
    try:
        return auth.resolve(token)
    except auth.AuthError:
        st.session_state.clear()
        st.warning("Your session has ended. Please log in again.")
        return None


def run(action):
    """Call the workflow and show a refusal or failure as a message instead of a stack trace."""
    try:
        return action()
    except access.AccessDenied as error:
        st.error(f"Refused: {error}")
    except NotWaiting as error:
        st.info(str(error))
    except auth.AuthError:
        st.session_state.clear()
        st.rerun()
    return None


# ---------- sidebar: login ----------

def sidebar() -> None:
    with st.sidebar:
        st.header("IT helpdesk")
        current = session()
        if current is None:
            login_form()
        else:
            user = db.get_user(current.user_id)
            st.success(f"Logged in as **{user.name}**")
            st.caption(f"{user.title} · {user.department} · role: {current.role}")
            if st.button("Log out", use_container_width=True):
                auth.logout(st.session_state["token"])
                st.session_state.clear()
                st.rerun()
        with st.expander("Running parts", expanded=False):
            st.caption(f"Mode: **{parts.mode()}**")
            for part, label in load_parts(parts.mode(), str(config.runtime_dir())).labels.items():
                st.caption(f"**{part}:** {label}")


def login_form() -> None:
    people = {u.id: f"{u.id} · {u.title} ({u.department})" for u in parts.users()}
    with st.form("login"):
        user_id = st.selectbox("User", list(people), format_func=people.get)
        password = st.text_input("Password", type="password")
        st.caption(f"Demo users only: every password is `{DEMO_PASSWORD}`.")
        if st.form_submit_button("Log in", use_container_width=True):
            try:
                st.session_state["token"] = auth.login(user_id, password).token
                st.session_state["chat"] = []
                st.rerun()
            except auth.AuthError as error:
                st.error(str(error))


# ---------- help chat ----------

def remember(role: str, text: str, outcome: Outcome | None = None) -> None:
    st.session_state.setdefault("chat", []).append({"role": role, "text": text, "outcome": outcome})


def show_outcome(outcome: Outcome) -> None:
    if outcome.refused:
        st.error(outcome.reply)
    else:
        st.markdown(outcome.reply or "_No reply._")
    if outcome.citations:
        with st.expander("Sources"):
            for c in outcome.citations:
                st.markdown(f"- **{c.source} / {c.document}**: {c.excerpt}")
    st.caption(f"{STATUS_ICONS.get(outcome.status, '')} Ticket {outcome.ticket_id}: {outcome.status}"
               + (f" · request {outcome.request_id}" if outcome.request_id else ""))


def help_tab(token: str) -> None:
    st.subheader("Ask for help")
    st.caption("Describe a problem (for example, a VPN fault) or ask for access to a system.")
    for message in st.session_state.get("chat", []):
        with st.chat_message(message["role"]):
            if message["outcome"] is not None:
                show_outcome(message["outcome"])
            else:
                st.markdown(message["text"])

    current = st.session_state.get("current")
    if current:
        next_step(token, current)

    text = st.chat_input("Describe your problem")
    if text:
        ticket = assistant().create_ticket(token, text)
        remember("user", text)
        with st.spinner("Working on it..."):
            outcome = run(lambda: assistant().submit(token, ticket.id))
        if outcome:
            remember("assistant", outcome.reply, outcome)
            st.session_state["current"] = ticket.id
        st.rerun()


def next_step(token: str, ticket_id: str) -> None:
    """Show what the ticket is waiting for: a confirmation, an answer, or the manager."""
    outcome = run(lambda: assistant().outcome(token, ticket_id))
    if outcome is None or outcome.waiting_for is None:
        st.session_state.pop("current", None)
        return
    if outcome.waiting_for == "confirmation":
        st.write("Did this solve your problem?")
        yes, no = st.columns(2)
        if yes.button("Yes, it is solved", key="solved", use_container_width=True):
            reply(lambda: assistant().confirm(token, ticket_id, True), "Yes, it is solved.")
        if no.button("No, I still need help", key="unsolved", use_container_width=True):
            reply(lambda: assistant().confirm(token, ticket_id, False), "No, I still need help.")
    elif outcome.waiting_for == "input":
        with st.form("answer", clear_on_submit=True):
            answer = st.text_input("Your answer to the policy check")
            if st.form_submit_button("Send") and answer.strip():
                reply(lambda: assistant().answer_question(token, ticket_id, answer), answer)
    elif outcome.waiting_for == "manager":
        st.info(f"Request {outcome.request_id} is waiting for your manager. Check **My tickets** later.")


def reply(action, said: str) -> None:
    remember("user", said)
    outcome = run(action)
    if outcome:
        remember("assistant", outcome.reply, outcome)
    st.rerun()


# ---------- my tickets ----------

def tickets_tab(token: str, user_id: str) -> None:
    st.subheader("My tickets")
    mine = parts.tickets_of(user_id)
    if not mine:
        st.caption("No tickets yet.")
    for ticket in mine:
        with st.container(border=True):
            st.markdown(f"{STATUS_ICONS.get(ticket.status, '')} **{ticket.id}** · {ticket.status}")
            st.write(ticket.text)
            if ticket.resolution:
                st.caption(ticket.resolution)
            if ticket.status == TicketStatus.OPEN and st.button("Open in chat", key=f"open-{ticket.id}"):
                outcome = run(lambda t=ticket: assistant().submit(token, t.id))
                if outcome:
                    remember("user", ticket.text)
                    remember("assistant", outcome.reply, outcome)
                    st.session_state["current"] = ticket.id
                    st.rerun()
    granted = access.grants_for(user_id)
    st.markdown("**Access you have through the assistant:** " + (", ".join(granted) if granted else "none"))


# ---------- manager approvals ----------

def approvals_tab(token: str) -> None:
    st.subheader("Waiting for your approval")
    pending = run(lambda: access.pending_for(token)) or []
    if not pending:
        st.caption("Nothing is waiting for you.")
    catalogue = db.entitlements()
    for request in pending:
        requester, entitlement = db.get_user(request.user_id), catalogue.get(request.entitlement_id)
        with st.container(border=True):
            st.markdown(f"**{entitlement.name if entitlement else request.entitlement_id}** for "
                        f"**{requester.name}** ({requester.title}, {requester.department})")
            st.write(f"Reason given: {request.justification}")
            st.caption(f"Request {request.id} · policy check: {request.reason or 'passed'}")
            approve, decline = st.columns(2)
            if approve.button("Approve", key=f"yes-{request.id}", type="primary", use_container_width=True):
                decide(token, request.id, True)
            if decline.button("Decline", key=f"no-{request.id}", use_container_width=True):
                decide(token, request.id, False)


def decide(token: str, request_id: str, approve: bool) -> None:
    with st.spinner("Recording your decision..."):
        outcome = run(lambda: assistant().decide(token, request_id, approve))
    if outcome:
        st.session_state["flash"] = f"Request {request_id}: ticket {outcome.ticket_id} is now {outcome.status}."
    st.rerun()


# ---------- IT staff: queue and audit log ----------

def it_tab() -> None:
    st.subheader("Tickets with a person in IT")
    queue = parts.escalated_tickets()
    if queue:
        st.dataframe([{"ticket": t.id, "user": t.user_id, "text": t.text, "note": t.resolution} for t in queue],
                     hide_index=True, use_container_width=True)
    else:
        st.caption("The queue is empty.")

    st.subheader("Audit log")
    st.caption("Personal data is masked before it is written.")
    entries = list(reversed(audit.read()))
    events = sorted({e["event"] for e in entries})
    refusals = [e for e in entries if e["event"] in ("access.refused", "access.denied", "tool.blocked", "mcp.refused")]
    st.metric("Refusals and blocked calls", len(refusals))
    chosen = st.multiselect("Events", events, placeholder="All events")
    shown = [e for e in entries if not chosen or e["event"] in chosen]
    st.dataframe([{"time": e["time"], "event": e["event"], "user": e["user_id"], "details": str(e["details"])}
                  for e in shown[:500]], hide_index=True, use_container_width=True)


# ---------- page ----------

def main() -> None:
    st.set_page_config(page_title="IT helpdesk assistant", page_icon="🛠️", layout="wide")
    sidebar()
    current = session()
    if current is None:
        st.title("IT helpdesk and access request assistant")
        st.write("Log in on the left to raise a ticket, follow your requests or approve your team's access.")
        return

    if flash := st.session_state.pop("flash", None):
        st.success(flash)
    token = st.session_state["token"]
    names = ["Help", "My tickets"]
    if current.role == Role.MANAGER or parts.has_reports(current.user_id):
        names.append("Approvals")
    if current.role == Role.IT_STAFF:
        names.append("IT queue and audit")
    tabs = dict(zip(names, st.tabs(names)))
    with tabs["Help"]:
        help_tab(token)
    with tabs["My tickets"]:
        tickets_tab(token, current.user_id)
    if "Approvals" in tabs:
        with tabs["Approvals"]:
            approvals_tab(token)
    if "IT queue and audit" in tabs:
        with tabs["IT queue and audit"]:
            it_tab()


main()
