"""LangGraph workflow for one complaint (Day 3). Design: docs/WORKFLOWS.md, section 2.

Flow:
  mask -> classify (AI) -> emergency_rules (code) -> [house_rules_rag] -> route (code) -> same_problem (code + AI)
       -> draft (AI) -> branch:
      linked     -> the same common-area problem as an open ticket: joined to it, no draft (FR-30, Day 7)
      auto_reply -> send now (rule quoted), status "auto_replied"
      staff      -> fixed acknowledgement from code, status "open" (or "not_sorted")
      approval   -> wait_for_approval (interrupt), status "waiting_approval"

The graph only DECIDES (route, status, texts). Saving to the database and sending Telegram messages is done
by app/ai/workflow.py and the bot, so the graph can be tested without either.

Approval route (step 4): the graph PAUSES in wait_for_approval (LangGraph interrupt). The paused state is kept
in Postgres (app/ai/checkpoint.py), so it survives a restart. When staff approve or reject on the website,
app/ai/workflow.decide() resumes the graph with their decision and the (possibly edited) reply.
"""

import uuid
from functools import lru_cache
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.ai.checkpoint import postgres_saver, thread_config
from app.ai.house_rules import pick_rule
from app.ai.llm import call_structured, load_prompt, remove_tags
from app.ai.masking import mask_personal_data
from app.ai.routing import decide_route
from app.ai.rules import apply_emergency_rules
from app.ai.same_problem import can_group, candidates_for, candidates_text, chosen
from app.ai.schemas import Classification, Draft, SameProblemPick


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
    ai_reason: str
    emergency_rules_matched: list[str]
    rule_quoted: str | None
    route: str  # final route: auto_reply, staff, approval
    route_reasons: list[str]
    draft_reply: str
    job_note: str
    status: str  # new, not_sorted, auto_replied, open, waiting_approval, ...
    final_reply: str  # approval route: the text staff approved, sent to the resident
    decided_by: int  # approval route: staff_users.id
    same_as: int  # linked: the open ticket with the same common-area problem (FR-30)
    same_reason: str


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
        "ai_reason": result.reason,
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
        rule_ref=(state.get("rule_quoted") or "").split(":")[0] or None,
    )
    return {"route": route, "route_reasons": reasons}


def same_problem_node(state: ComplaintState) -> ComplaintState:
    """FR-30: is this the same common-area problem as an open ticket? Code finds candidates, the AI picks one.

    Skipped for everything that is not a common-area problem report going to staff (app/ai/same_problem.py).
    The AI only sees the masked message and the candidates' AI-written job notes. Any failure -> not linked.
    """
    if not can_group(state):
        return {}
    block, candidates = candidates_for(state["complaint_id"], state["complaint_type"])
    if not candidates:
        return {}
    prompt = (load_prompt("same_problem").replace("{block}", block or "unknown")
              .replace("{tickets}", candidates_text(candidates)).replace("{complaint}", state["masked_text"]))
    pick = call_structured("same_problem", prompt, SameProblemPick, state.get("complaint_id"))
    match = chosen(candidates, pick.same_as) if pick else None
    return {"same_as": match.id, "same_reason": pick.reason} if match else {}


def draft_node(state: ComplaintState) -> ComplaintState:
    """AI step 3: reply wording + a job note. Skipped when the AI could not sort the complaint."""
    if not state.get("ai_ok"):
        return {}
    prompt = load_prompt("draft_reply").format(
        route=state["route"],
        complaint_type=state.get("complaint_type", "other"),
        urgency=state.get("urgency", "normal"),
        location=state.get("location", "unknown"),
        rule=state.get("rule_quoted") or "",
        complaint=state["masked_text"],
    )
    draft = call_structured("draft", prompt, Draft, state.get("complaint_id"))
    if draft is None:
        return {}
    return {"draft_reply": draft.reply_to_resident.strip(), "job_note": draft.job_note_for_contractor.strip()}


def finish_node(state: ComplaintState) -> ComplaintState:
    """Final status. An auto-reply needs both a quoted rule and a draft; otherwise a person takes over."""
    route = state["route"]
    if state.get("same_as"):
        return {"status": "linked"}  # app/ai/workflow.py joins it to the main ticket
    if route == "auto_reply" and not state.get("draft_reply"):
        return {"route": "staff", "route_reasons": state["route_reasons"] + ["auto_reply_blocked:no_draft"],
                "status": "open"}
    if route == "auto_reply":
        return {"status": "auto_replied"}
    if route == "approval":
        return {"status": "waiting_approval"}  # step 4: pause here until staff approve
    return {"status": "open" if state.get("ai_ok") else "not_sorted"}


def wait_for_approval_node(state: ComplaintState) -> ComplaintState:
    """Pauses here until staff decide. `interrupt` returns what workflow.decide() resumes with."""
    decision = interrupt({"complaint_id": state.get("complaint_id"), "draft_reply": state.get("draft_reply")})
    return {
        "status": "approved" if decision["approve"] else "rejected",
        "final_reply": decision["reply"],
        "decided_by": decision["staff_id"],
    }


def build_graph(checkpointer=None):  # noqa: ANN001, ANN201
    graph = StateGraph(ComplaintState)
    graph.add_node("mask", mask_node)
    graph.add_node("classify", classify_node)
    graph.add_node("emergency_rules", emergency_rules_node)
    graph.add_node("house_rules", house_rules_node)
    graph.add_node("route", route_node)
    graph.add_node("same_problem", same_problem_node)
    graph.add_node("draft", draft_node)
    graph.add_node("finish", finish_node)
    graph.add_node("wait_for_approval", wait_for_approval_node)
    graph.add_edge(START, "mask")
    graph.add_edge("mask", "classify")
    graph.add_edge("classify", "emergency_rules")
    graph.add_conditional_edges(
        "emergency_rules", lambda state: "house_rules" if needs_house_rules(state) else "route",
        ["house_rules", "route"],
    )
    graph.add_edge("house_rules", "route")
    graph.add_edge("route", "same_problem")
    graph.add_conditional_edges(  # a joined report needs no draft: the main ticket already has a job note
        "same_problem", lambda state: "finish" if state.get("same_as") else "draft", ["finish", "draft"],
    )
    graph.add_edge("draft", "finish")
    graph.add_conditional_edges(
        "finish", lambda state: "wait_for_approval" if state["status"] == "waiting_approval" else END,
        ["wait_for_approval", END],
    )
    graph.add_edge("wait_for_approval", END)
    return graph.compile(checkpointer=checkpointer)


@lru_cache
def complaint_graph():  # noqa: ANN201
    """The graph used by the bot: paused approvals are kept in Postgres."""
    return build_graph(postgres_saver())


@lru_cache
def trial_graph():  # noqa: ANN201
    """For try scripts and the test set (no real ticket): paused approvals are kept in memory only."""
    return build_graph(InMemorySaver())


def run_graph(complaint_id: int | None, complaint_text: str) -> ComplaintState:
    """Runs until the end, or until the approval pause. Finished workflows are removed from the checkpoint store."""
    start = {"complaint_id": complaint_id, "original_text": complaint_text}
    if complaint_id is None:
        return trial_graph().invoke(start, {"configurable": {"thread_id": f"trial-{uuid.uuid4()}"}})
    config = thread_config(complaint_id)
    state = complaint_graph().invoke(start, config)
    if state.get("status") != "waiting_approval":
        postgres_saver().delete_thread(config["configurable"]["thread_id"])  # nothing to resume
    state.pop("__interrupt__", None)
    return state
