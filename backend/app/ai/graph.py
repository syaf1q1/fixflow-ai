"""LangGraph workflow for one complaint (Day 3). Design: docs/WORKFLOWS.md, section 2.

Flow:
  mask -> classify (AI) -> emergency_rules (code) -> [house_rules_rag] -> route (code) -> draft (AI) -> branch:
      auto_reply -> send now (rule quoted), status "auto_replied"
      staff      -> fixed acknowledgement from code, status "open" (or "not_sorted")
      approval   -> wait_for_approval (interrupt), status "waiting_approval"

The approval pause uses a LangGraph interrupt with the Postgres checkpointer (same pattern as the
SupportDesk LangGraph project). Staff approval on the website resumes the graph.
"""

from typing import TypedDict

from app.ai.masking import mask_personal_data
from app.ai.routing import decide_route
from app.ai.rules import apply_emergency_rules


class ComplaintState(TypedDict, total=False):
    complaint_id: int
    original_text: str
    masked_text: str
    ai_ok: bool
    complaint_type: str
    ai_urgency: str
    urgency: str
    location: str  # common_area, own_unit, unknown
    request_type: str  # report_problem, ask_rule, request_permission, other
    suggested_route: str
    emergency_rules_matched: list[str]
    rule_quoted: str | None
    route: str  # final route: auto_reply, staff, approval
    route_reasons: list[str]
    draft_reply: str
    job_note: str
    status: str  # new, not_sorted, auto_replied, open, waiting_approval, ...


def mask_node(state: ComplaintState) -> ComplaintState:
    return {"masked_text": mask_personal_data(state["original_text"])}


def classify_node(state: ComplaintState) -> ComplaintState:
    # TODO (Day 3): call the LLM with prompts/classify.md and structured output (schemas.Classification).
    #   Send only state["masked_text"]. Return ai_ok=True plus the fields.
    #   On invalid output: retry once, then return {"ai_ok": False}.
    #   On timeout / API error: return {"ai_ok": False} so staff still see the complaint (FR-16).
    #   Log model, tokens, time and cost.
    raise NotImplementedError


def emergency_rules_node(state: ComplaintState) -> ComplaintState:
    urgency, matched = apply_emergency_rules(state.get("ai_urgency", "normal"), state["original_text"])
    return {"urgency": urgency, "emergency_rules_matched": matched}


def needs_house_rules(state: ComplaintState) -> bool:
    """Search the house rules for rule questions, own-unit faults and permission requests."""
    if not state.get("ai_ok"):
        return False
    return state.get("request_type") in ("ask_rule", "request_permission") or state.get("location") == "own_unit"


def house_rules_node(state: ComplaintState) -> ComplaintState:
    # TODO (Day 3): search house_rule_chunks (pgvector) and quote the best rule.
    #   If nothing is close enough -> rule_quoted = None (routing then blocks auto_reply).
    raise NotImplementedError


def route_node(state: ComplaintState) -> ComplaintState:
    route, reasons = decide_route(
        ai_route=state.get("suggested_route"),
        ai_ok=state.get("ai_ok", False),
        urgency=state.get("urgency", "normal"),
        emergency_matched=state.get("emergency_rules_matched", []),
        request_type=state.get("request_type"),
        location=state.get("location"),
        rule_found=bool(state.get("rule_quoted")),
        text=state["original_text"],
    )
    return {"route": route, "route_reasons": reasons}


def draft_node(state: ComplaintState) -> ComplaintState:
    # TODO (Day 3): call the LLM with prompts/draft_reply.md (schemas.Draft).
    #   Skip the LLM when ai_ok is False (staff write the reply themselves).
    raise NotImplementedError


def send_auto_reply_node(state: ComplaintState) -> ComplaintState:
    # TODO (Day 3): send draft_reply via the bot + "Type /staff FF-xxxxxx to reach the office". Status "auto_replied".
    raise NotImplementedError


def open_staff_ticket_node(state: ComplaintState) -> ComplaintState:
    # TODO (Day 3): send the fixed MESSAGES["received"] (or MESSAGES["emergency"]) with the ticket number.
    #   Status "open", or "not_sorted" when ai_ok is False.
    raise NotImplementedError


def wait_for_approval_node(state: ComplaintState) -> ComplaintState:
    # TODO (Day 3): interrupt(); staff approve or reject on the website; then send the approved text.
    raise NotImplementedError


def build_graph():  # noqa: ANN201
    # TODO (Day 3): build the StateGraph with the nodes above:
    #   conditional edge after emergency_rules -> house_rules_node when needs_house_rules(state)
    #   route_node -> draft_node -> conditional edge on state["route"] to the three end nodes
    #   Postgres checkpointer for the approval interrupt.
    raise NotImplementedError
