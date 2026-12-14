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

from app.ai.house_rules import pick_rule
from app.ai.llm import call_structured, load_prompt, remove_tags
from app.ai.masking import mask_personal_data
from app.ai.routing import decide_route
from app.ai.rules import apply_emergency_rules
from app.ai.schemas import Classification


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
    """FR-15: remove emails, IC and phone numbers, and our prompt tags, before anything goes to the AI."""
    return {"masked_text": remove_tags(mask_personal_data(state["original_text"]))}


def classify_node(state: ComplaintState) -> ComplaintState:
    """AI step 1: sort the complaint. Only the masked text is sent. Any failure -> ai_ok False (goes to staff)."""
    prompt = load_prompt("classify").format(complaint=state["masked_text"])
    result = call_structured("classify", prompt, Classification, state.get("complaint_id"))
    if result is None:
        return {"ai_ok": False}
    return {
        "ai_ok": True,
        "complaint_type": result.complaint_type,
        "ai_urgency": result.urgency,
        "location": result.location,
        "request_type": result.request_type,
        "suggested_route": result.suggested_route,
        "route_reasons": [f"AI: {result.reason}"],
    }


def emergency_rules_node(state: ComplaintState) -> ComplaintState:
    urgency, matched = apply_emergency_rules(state.get("ai_urgency", "normal"), state["original_text"])
    return {"urgency": urgency, "emergency_rules_matched": matched}


def needs_house_rules(state: ComplaintState) -> bool:
    """Search the house rules for rule questions, own-unit faults and permission requests."""
    if not state.get("ai_ok"):
        return False
    return state.get("request_type") in ("ask_rule", "request_permission") or state.get("location") == "own_unit"


def house_rules_node(state: ComplaintState) -> ComplaintState:
    """RAG: quote the house rule that answers the complaint, or None when there is none (then no auto-reply)."""
    match = pick_rule(state["masked_text"], state.get("complaint_id"))
    return {"rule_quoted": f"{match.rule_ref}: {match.text}" if match else None}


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
