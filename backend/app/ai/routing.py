"""Final route for each complaint (docs/WORKFLOWS.md, section 2).

The AI suggests one of three routes. This code makes the final decision:
  auto_reply  - the bot answers at once, quoting a house rule
  staff       - a ticket for JMB staff to act on (all emergencies go here)
  approval    - JMB must decide; staff approve the draft before it is sent

Code can only make a route safer (auto_reply -> staff/approval). It never turns staff or approval into auto_reply.
"""

import re
from typing import Literal

Route = Literal["auto_reply", "staff", "approval"]
ROUTES: tuple[str, ...] = ("auto_reply", "staff", "approval")

# Words that mean the JMB must decide: money or legal action. Malay and English.
APPROVAL_PATTERNS: dict[str, list[str]] = {
    "money": [
        r"\bcompensat\w*",
        r"\brefund\w*",
        r"\breimburse\w*",
        r"\bdeposit\b",
        r"\bpampasan\b",
        r"\bganti\s*rugi\b",
        r"\bbayaran\s+balik\b",
        r"\btuntutan\b",
    ],
    "legal": [
        r"\blawyers?\b",
        r"\blegal\s+action\b",
        r"\bsue\b",
        r"\bcourt\b",
        r"\btribunal\b",
        r"\bpeguam\b",
        r"\bsaman\b",
        r"\bmahkamah\b",
    ],
}

# Problems that may come from common property or another unit, so someone must inspect first.
INSPECTION_PATTERNS: dict[str, list[str]] = {
    "ceiling_leak": [
        r"\bceiling\b",
        r"\bsiling\b",
        r"\bsyiling\b",
    ],
    "from_above": [
        r"\bfrom\s+(the\s+)?(unit\s+)?(above|upstairs)\b",
        r"\bunit\s+(above|upstairs)\b",
        r"\bdari\s+(unit\s+|rumah\s+)?atas\b",
        r"\bunit\s+atas\b",
    ],
    "seepage": [
        r"\bseep\w*",
        r"\bresapan\b",
        r"\brembes\w*",
    ],
    "wall_crack": [
        r"\bcrack\w*\s+(in|on)\s+(the\s+)?wall",
        r"\bwall\s+crack\w*",
        r"\bdinding\s+retak\b",
        r"\bretak\w*\s+(pada\s+|di\s+)?dinding\b",
    ],
}

# A fault inside the resident's own unit may only be auto-answered with the rule that says such repairs are the
# owner's job. Found in the AI test set: a vague "something is wrong at my unit" was auto-answered with the
# ceiling-leak inspection rule (Rule 7.3) by one model. Any other rule -> a person answers.
OWN_UNIT_RULES = {"Rule 7.1"}

_APPROVAL_RE = {name: [re.compile(p, re.IGNORECASE) for p in pats] for name, pats in APPROVAL_PATTERNS.items()}
_INSPECTION_RE = {name: [re.compile(p, re.IGNORECASE) for p in pats] for name, pats in INSPECTION_PATTERNS.items()}


def _matches(text: str, compiled: dict[str, list[re.Pattern[str]]]) -> list[str]:
    return [name for name, patterns in compiled.items() if any(p.search(text) for p in patterns)]


def find_approval_words(text: str) -> list[str]:
    return _matches(text, _APPROVAL_RE)


def find_inspection_words(text: str) -> list[str]:
    return _matches(text, _INSPECTION_RE)


def decide_route(
    *,
    ai_route: str | None,
    ai_ok: bool,
    urgency: str,
    emergency_matched: list[str],
    request_type: str | None,
    location: str | None,
    rule_found: bool,
    text: str,
    rule_ref: str | None = None,
) -> tuple[Route, list[str]]:
    """Return (final route, reasons). Reasons are shown to staff on the ticket page."""
    # 1. AI failed or returned nothing usable: a person must look at it (FR-16).
    if not ai_ok:
        return "staff", ["ai_not_sorted"]

    # 2. Emergencies always go to staff, at the top of the queue.
    if emergency_matched or urgency == "emergency":
        return "staff", ["emergency"]

    reasons: list[str] = []

    # 3. Money or legal words: the JMB decides.
    approval_words = find_approval_words(text)
    if approval_words:
        return "approval", [f"needs_decision:{w}" for w in approval_words]

    # 4. Asking for permission or an exception is always a JMB decision.
    if request_type == "request_permission":
        return "approval", ["permission_request"]

    route: str = ai_route if ai_route in ROUTES else "staff"
    if ai_route not in ROUTES:
        reasons.append("unknown_ai_route")

    if route != "auto_reply":
        return route, reasons  # type: ignore[return-value]

    # 5. Auto-reply is allowed only when every check passes. Otherwise a person handles it.
    blocked: list[str] = []
    if urgency not in ("low", "normal"):
        blocked.append(f"urgency_{urgency}")
    if not rule_found:
        blocked.append("no_rule_to_quote")
    asking_rule = request_type == "ask_rule"
    own_unit_fault = request_type == "report_problem" and location == "own_unit"
    if not (asking_rule or own_unit_fault):
        blocked.append("not_a_policy_case")
    if own_unit_fault and rule_found and rule_ref not in OWN_UNIT_RULES:
        blocked.append("own_unit_needs_owner_rule")
    blocked += [f"needs_inspection:{w}" for w in find_inspection_words(text)]

    if blocked:
        return "staff", reasons + [f"auto_reply_blocked:{b}" for b in blocked]
    return "auto_reply", reasons
