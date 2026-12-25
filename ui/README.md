# Streamlit UI (D Asritha)

Login, help chat, my tickets, manager approvals, and an IT queue with the audit log.

```bash
streamlit run ui/app.py                     # demo mode: needs nothing else running
```

| Tab | Who sees it | What it does |
|-----|-------------|--------------|
| Help | everyone | Chat that raises a ticket, shows the answer and its sources, then asks "did this solve it?" or the policy check's question |
| My tickets | everyone | Your tickets, their status, and the access the assistant has granted you |
| Approvals | managers | Access requests from your own team: Approve or Decline |
| IT queue and audit | IT staff | Escalated tickets, refusal count and the masked audit log |

Who you are comes only from the login form; the chat text never changes it. Every button passes the login
token to `helpdesk.workflow.Assistant`, which rereads the user and role from the database.

## Modes

Set `HELPDESK_UI_MODE`:

- `demo` (default): both MCP servers run in-process; the classifier, knowledge base and governance agent
  are the stand-ins from `helpdesk/stubs.py`.
- `live`: the MCP servers over HTTP, the Ollama classifier, the agentic RAG and the A2A governance agent.
  Start the services first:

  ```bash
  python -m helpdesk.mcp_servers              # ticketing on :8101, identity on :8102
  # and the A2A governance agent at HELPDESK_GOVERNANCE_URL, once it is merged
  HELPDESK_UI_MODE=live streamlit run ui/app.py
  ```

  A part that cannot be loaded falls back to its stand-in. The sidebar's **Running parts** says which
  part is real.

The wiring is in `ui/parts.py`. Tests: `pytest tests/test_ui.py`.
