"""Runs the AI workflow for one saved complaint and stores the result (Day 3 step 3).

The bot calls process_complaint() AFTER the complaint is saved, so nothing is lost if the AI is slow,
down or crashes: in that case the ticket is marked "not_sorted" and staff handle it (FR-16).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from langgraph.types import Command
from sqlalchemy import text

from app.ai import tracing
from app.ai.checkpoint import postgres_saver, thread_config
from app.ai.same_problem import link
from app.ai.graph import complaint_graph, run_graph
from app.audit import audit
from app.ai.rules import find_emergencies
from app.db import get_engine
from app.sla import sla_due


def save_result(complaint_id: int, state: dict[str, Any]) -> dict[str, Any]:
    """Writes what the workflow decided onto the ticket, plus events for the ticket history.

    Returns the state as saved: a report the AI joined to a ticket that was closed in the meantime becomes
    a normal staff ticket instead (the caller uses the returned state for the resident's message).
    """
    with get_engine().begin() as conn:
        created_at: datetime = conn.execute(
            text("SELECT created_at FROM complaints WHERE id = :c FOR UPDATE"), {"c": complaint_id}
        ).scalar_one()
        if state.get("status") == "linked":
            state = {**state, "status": "open"}  # saved as a staff ticket first, then joined below
        finished = state["status"] == "auto_replied"
        updated = conn.execute(
            text(
                "UPDATE complaints SET complaint_type = :type, urgency = :urgency, location = :location, "
                "request_type = :request_type, emergency_rules = :emergency, suggested_route = :suggested, "
                "route = :route, route_reasons = :reasons, ai_reason = :ai_reason, rule_quoted = :rule, "
                "draft_reply = :draft, job_note = :job_note, status = :status, sla_due_at = :due, "
                "closed_at = CASE WHEN :finished THEN now() ELSE NULL END "
                "WHERE id = :c AND status = 'new'"  # never overwrite a ticket staff already touched
            ),
            {
                "c": complaint_id,
                "type": state.get("complaint_type"),
                "urgency": state.get("urgency", "normal"),
                "location": state.get("location"),
                "request_type": state.get("request_type"),
                "emergency": state.get("emergency_rules_matched", []),
                "suggested": state.get("suggested_route"),
                "route": state["route"],
                "reasons": state.get("route_reasons", []),
                "ai_reason": state.get("ai_reason"),
                "rule": state.get("rule_quoted"),
                "draft": state.get("draft_reply"),
                "job_note": state.get("job_note"),
                "status": state["status"],
                "due": None if finished else sla_due(created_at, state.get("urgency")),
                "finished": finished,
            },
        )
        events = []
        if state.get("ai_ok"):
            events.append(("ai", "sorted", f"{state.get('complaint_type')}, {state.get('urgency')}, "
                                           f"{state.get('location')}, {state.get('request_type')}"))
        events.append(("system", "routed", f"{state['route']}: {', '.join(state.get('route_reasons', [])) or 'ok'}"))
        if finished:
            events.append(("system", "auto_replied", state.get("rule_quoted", "")[:60]))
        for actor, event, detail in events:
            conn.execute(
                text("INSERT INTO complaint_events (complaint_id, actor_type, event, detail) VALUES (:c, :a, :e, :d)"),
                {"c": complaint_id, "a": actor, "e": event, "d": detail},
            )
        if updated.rowcount == 0:  # staff already took over this ticket: leave it as it is
            return {k: v for k, v in state.items() if k not in ("same_as", "same_reason")}
        if state.get("same_as"):
            if link(conn, complaint_id, state["same_as"], state.get("urgency"), state.get("same_reason") or ""):
                state = {**state, "status": "linked"}
            else:  # the main ticket was closed or changed while the AI was thinking: keep it as its own ticket
                state = {k: v for k, v in state.items() if k not in ("same_as", "same_reason")}
    return state


def fallback_state(complaint_text: str) -> dict[str, Any]:
    """Used when the workflow itself crashed: staff get the ticket, emergencies still count."""
    emergencies = find_emergencies(complaint_text)
    return {
        "ai_ok": False, "route": "staff", "route_reasons": ["ai_not_sorted", "workflow_error"],
        "status": "not_sorted", "urgency": "emergency" if emergencies else "normal",
        "emergency_rules_matched": emergencies,
    }


def process_complaint(complaint_id: int, complaint_text: str, logged_by_staff: bool = False) -> dict[str, Any]:
    """Runs the graph and saves the result. Never raises: the resident always gets an answer.

    A complaint logged by staff (phone, counter) has no Telegram chat to auto-reply to, so route A becomes a
    staff ticket: the staff member reads the house-rule answer to the person instead.
    """
    ticket = f"FF-{complaint_id:06d}"
    with tracing.trace(ticket, ticket=ticket, tags=["complaint", "staff-logged" if logged_by_staff else "telegram"]) as run:
        try:
            state = run_graph(complaint_id, complaint_text)
        except Exception as error:  # noqa: BLE001
            print(f"AI workflow failed for complaint {complaint_id}: {type(error).__name__}. Sent to staff.")
            state = fallback_state(complaint_text)
        if logged_by_staff and state.get("route") == "auto_reply":
            state = {**state, "route": "staff", "status": "open",
                     "route_reasons": [*state.get("route_reasons", []), "logged_by_staff"]}
        saved = save_result(complaint_id, state)
        run.done(output=decided(saved))
    return saved


def decided(state: dict[str, Any]) -> dict[str, Any]:
    """What the code decided, for the trace (no complaint text, no resident details)."""
    keys = ("ai_ok", "complaint_type", "ai_urgency", "urgency", "emergency_rules_matched", "location", "request_type",
            "suggested_route", "route", "route_reasons", "status", "same_as")
    return {key: state.get(key) for key in keys if state.get(key) is not None}


class DecisionError(Exception):
    """The ticket cannot be decided (not found, or not waiting for approval)."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class Decision:
    complaint_id: int
    chat_id: int
    status: str  # approved or rejected
    reply: str


def decide(complaint_id: int, staff_id: int, approve: bool, reply: str) -> Decision:
    """Staff approve or reject an approval ticket. Resumes the paused graph, then saves the decision.

    The caller sends `reply` to the resident (only text a person approved is ever sent on this route).
    """
    with get_engine().begin() as conn:
        row = conn.execute(
            text(
                "SELECT c.status, r.telegram_chat_id FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
                "WHERE c.id = :c FOR UPDATE OF c"  # two staff clicking at once: the second one waits, then fails
            ),
            {"c": complaint_id},
        ).first()
        if row is None:
            raise DecisionError(404, "Ticket not found.")
        if row.status != "waiting_approval":
            raise DecisionError(409, "This ticket is not waiting for approval.")

        config = thread_config(complaint_id)
        decision = {"approve": approve, "reply": reply, "staff_id": staff_id}
        if postgres_saver().get_tuple(config) is not None:
            state = complaint_graph().invoke(Command(resume=decision), config)
            status = state["status"]
            postgres_saver().delete_thread(config["configurable"]["thread_id"])
        else:  # e.g. a ticket made before step 4: nothing paused, decide in the database only
            status = "approved" if approve else "rejected"

        conn.execute(
            text(
                "UPDATE complaints SET status = :s, draft_reply = :reply, approved_by = :staff, "
                "closed_at = CASE WHEN :rejected THEN now() ELSE NULL END, sla_due_at = "
                "CASE WHEN :rejected THEN NULL ELSE sla_due_at END WHERE id = :c"
            ),
            {"s": status, "reply": reply, "staff": staff_id, "c": complaint_id, "rejected": status == "rejected"},
        )
        conn.execute(
            text("INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event, detail) "
                 "VALUES (:c, 'staff', :staff, :e, :d)"),
            {"c": complaint_id, "staff": staff_id, "e": status, "d": reply[:200]},
        )
        audit(conn, "staff", staff_id, f"{'approve' if approve else 'reject'}_complaint", f"complaint:{complaint_id}")
    return Decision(complaint_id, row.telegram_chat_id, status, reply)
