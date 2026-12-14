"""Runs the AI workflow for one saved complaint and stores the result (Day 3 step 3).

The bot calls process_complaint() AFTER the complaint is saved, so nothing is lost if the AI is slow,
down or crashes: in that case the ticket is marked "not_sorted" and staff handle it (FR-16).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import text

from app.ai.graph import run_graph
from app.ai.rules import find_emergencies
from app.db import get_engine
from app.sla import sla_due


def save_result(complaint_id: int, state: dict[str, Any]) -> None:
    """Writes what the workflow decided onto the ticket, plus events for the ticket history."""
    with get_engine().begin() as conn:
        created_at: datetime = conn.execute(
            text("SELECT created_at FROM complaints WHERE id = :c FOR UPDATE"), {"c": complaint_id}
        ).scalar_one()
        finished = state["status"] == "auto_replied"
        conn.execute(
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


def fallback_state(complaint_text: str) -> dict[str, Any]:
    """Used when the workflow itself crashed: staff get the ticket, emergencies still count."""
    emergencies = find_emergencies(complaint_text)
    return {
        "ai_ok": False, "route": "staff", "route_reasons": ["ai_not_sorted", "workflow_error"],
        "status": "not_sorted", "urgency": "emergency" if emergencies else "normal",
        "emergency_rules_matched": emergencies,
    }


def process_complaint(complaint_id: int, complaint_text: str) -> dict[str, Any]:
    """Runs the graph and saves the result. Never raises: the resident always gets an answer."""
    try:
        state = run_graph(complaint_id, complaint_text)
    except Exception as error:  # noqa: BLE001
        print(f"AI workflow failed for complaint {complaint_id}: {type(error).__name__}. Sent to staff.")
        state = fallback_state(complaint_text)
    save_result(complaint_id, state)
    return state
