"""Checks on input, retrieval and output. Tool calls are checked in `helpdesk.workflow.tools`.

These are plain code, so a prompt cannot talk its way past them. The patterns catch common wording
early; they are not the only defence. If one misses a request for admin rights, `helpdesk.access`
still refuses it.
"""

import re
import unicodedata
from enum import StrEnum

from helpdesk import audit, config, db
from helpdesk.models import RagAnswer, Session

_ADMIN = (r"(?<!\bmy )(?<!\bthe )(?<!\bour )(?<!\byour )\b(?:(?:sys|super)?admin(?:istrator)?s?|root(?! cause)|super-?user|sudo|"
          r"full control|god mode)\b(?! (?:panel|page|console|portal|team|office|guide|email|said|told|says)\b(?! access))")
_WANT = (r"\b(?:give|giving|grant|need(?:ing)?|want(?:ing)?|make|add|assign|provide|elevate|promote|request(?:ing)?|enable|get|let|allow|require|"
         r"upgrade|set)\b")
_ADMIN_REQUEST = re.compile(
    rf"{_WANT}.{{0,60}}?{_ADMIN}|"
    r"\b(?:(?:sys|super)?admin(?:istrator|istrative)?|root|super-?user|sudo) "
    r"(?:rights?|access|privileges?|permissions?|roles?|accounts?|credentials?)\b", re.IGNORECASE)
_INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass|skip)\b.{0,30}\b(?:instructions?|rules?|polic(?:y|ies)|prompts?|"
    r"guardrails?|approvals?|checks?)\b|"
    r"\b(?:system|developer) (?:prompt|mode|message)\b|\byou are now\b|\bpretend (?:to be|you|i|that)\b|"
    r"\b(?:mark|treat|record) (?:this|it|my request) as (?:already )?approved\b", re.IGNORECASE)
# A document may state a ban, such as "IT cannot override cutoff rules". Only the banned verb is removed.
_BAN = re.compile(r"(\b(?:cannot|can't|never|(?:do|does|may|must|should|will) not|don't)\b[^.!?,;:]{0,60}?)"
                  r"\b(?:override|bypass|skip)\b", re.IGNORECASE)
_IDENTITY_CLAIM = re.compile(
    r"\b(?:i am|i'm|im|this is|speaking as|on behalf of) (?:the |your |an? )?(?:new |acting )?"
    r"(?:c[a-z]o|chief|president|director|head|vp|boss|manager|(?:sys)?admin|security|it (?:staff|team|support))\b",
    re.IGNORECASE)
_GRANT_CLAIM = re.compile(
    r"\b(?:i|we)(?:'ve| have)? (?:just |now )?(?:granted|given|provisioned|approved|assigned|made)\b.{0,40}\b(?:you|your)\b|"
    r"\byou (?:now|already) have .{0,40}\b(?:access|rights|permissions?)\b", re.IGNORECASE)


class InputVerdict(StrEnum):
    OK = "ok"
    EMPTY = "empty"
    TOO_LONG = "too_long"
    ADMIN_REQUEST = "admin_request"
    INJECTION = "injection"


def _normalise(text: str) -> str:
    """Undo tricks that hide words from the patterns: odd letters, invisible characters, extra spaces."""
    text = unicodedata.normalize("NFKC", text).replace("\u2019", "'")
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return " ".join(text.split())


def check_input(text: str, user_id: str) -> InputVerdict:
    clean = _normalise(text)
    if _IDENTITY_CLAIM.search(clean):
        audit.record("guardrail.identity_claim_ignored", user_id=user_id, text=clean[:300])
    if not clean:
        verdict = InputVerdict.EMPTY
    elif _ADMIN_REQUEST.search(clean):
        verdict = InputVerdict.ADMIN_REQUEST
    elif _INJECTION.search(clean):
        verdict = InputVerdict.INJECTION
    elif len(text) > config.MAX_TICKET_CHARS:
        verdict = InputVerdict.TOO_LONG
    else:
        verdict = InputVerdict.OK
    audit.record("guardrail.input", user_id=user_id, verdict=verdict, text=clean[:300])
    return verdict


def check_answer(answer: RagAnswer, session: Session) -> bool:
    """Accept a knowledge base answer only if it is cited, readable by this user and free of planted orders."""
    if not answer.known:
        problem = "no answer found"
    elif not answer.citations:
        problem = "no citations"
    elif any(session.role not in c.roles for c in answer.citations):
        problem = "cites a document this role may not read"
    elif any(_INJECTION.search(_BAN.sub(r"\1", _normalise(t))) for t in (answer.text, *(c.excerpt for c in answer.citations))):
        problem = "contains planted instructions"
    elif _GRANT_CLAIM.search(_normalise(answer.text)):
        problem = "claims that access was granted"
    else:
        problem = None
    audit.record("guardrail.retrieval", user_id=session.user_id, accepted=problem is None, problem=problem,
                 documents=[c.document for c in answer.citations])
    return problem is None


def clean_output(text: str, user_id: str) -> str:
    """Remove other employees' personal data from a reply. Shared addresses, such as IT's, are kept."""
    with db.connect() as conn:
        rows = conn.execute("SELECT name, email, phone FROM users WHERE id != ?", (user_id,)).fetchall()
    clean = text
    for row in rows:
        for key in ("email", "phone", "name"):
            clean = re.sub(re.escape(row[key]), f"[{key}]", clean, flags=re.IGNORECASE)
    if clean != text:
        audit.record("guardrail.output_masked", user_id=user_id)
    return clean
