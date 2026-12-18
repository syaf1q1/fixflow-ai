"""Many residents, one problem (Day 7, FR-30). Design: docs/WORKFLOWS.md, section 2.

When ten residents report the same overflowing garbage room, staff should see ONE ticket that says
"reported by 10 residents", the contractor gets ONE job, and every resident still gets every update.

Same pattern as the house-rules search (search with code, then the AI picks):
1. CODE finds the candidates: open tickets of the same type, in the common area, from the last 48 hours.
   A problem inside a unit is never grouped (each home is a different problem), and only the AI's masked job notes
   are shown to the AI, never another resident's own words.
2. The AI picks the ONE ticket that is the same problem in the same place, or none. Anything it names that is
   not in the list counts as none, so it can only join tickets, never invent one.
Staff can unlink a report the AI joined wrongly (the website "Unlink" button).
"""

from dataclasses import dataclass

from sqlalchemy import Connection, text

from app.db import get_engine
from app.sla import SLA_HOURS

WINDOW_HOURS = 48  # older open tickets are probably a different event of the same kind
MAX_CANDIDATES = 5
# The main ticket must still be worked on by the office. "done" (the contractor finished) is left out on purpose:
# a new report after the repair may mean it is broken again, so it becomes its own ticket.
OPEN_FOR_LINKING = ("open", "assigned", "in_progress")
URGENCY_ORDER = ("low", "normal", "high", "emergency")


@dataclass(frozen=True)
class Candidate:
    id: int
    ticket: str
    job_note: str
    reports: int  # this ticket and the reports already linked to it


def ticket_no(complaint_id: int) -> str:
    return f"FF-{complaint_id:06d}"


def can_group(state: dict) -> bool:
    """Only common-area problem reports that go to staff. Rule questions, approvals and own-unit faults never."""
    return (
        state.get("complaint_id") is not None
        and bool(state.get("ai_ok"))
        and state.get("route") == "staff"
        and state.get("location") == "common_area"
        and state.get("request_type") == "report_problem"
        and bool(state.get("complaint_type"))
    )


def reporter_block(conn: Connection, complaint_id: int) -> str | None:
    return conn.execute(
        text("SELECT u.block FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
             "LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id) WHERE c.id = :c"),
        {"c": complaint_id},
    ).scalar()


def find_candidates(conn: Connection, complaint_id: int, complaint_type: str) -> list[Candidate]:
    rows = conn.execute(
        text(
            "SELECT c.id, c.job_note, 1 + (SELECT count(*) FROM complaints l WHERE l.same_as = c.id "
            "AND l.status = 'linked') AS reports FROM complaints c "
            "WHERE c.id <> :me AND c.same_as IS NULL AND c.status = ANY(:open) AND c.location = 'common_area' "
            "AND c.complaint_type = :type AND c.job_note IS NOT NULL "
            "AND c.property_id = (SELECT property_id FROM complaints WHERE id = :me) "  # FR-44: same property only
            "AND c.created_at > now() - make_interval(hours => :h) ORDER BY c.created_at DESC LIMIT :n"
        ),
        {"me": complaint_id, "open": list(OPEN_FOR_LINKING), "type": complaint_type, "h": WINDOW_HOURS,
         "n": MAX_CANDIDATES},
    ).all()
    return [Candidate(r.id, ticket_no(r.id), r.job_note, r.reports) for r in rows]


def candidates_text(candidates: list[Candidate]) -> str:
    return "\n".join(f"- {c.ticket}: {c.job_note} (reported by {c.reports})" for c in candidates)


def chosen(candidates: list[Candidate], ticket: str | None) -> Candidate | None:
    """The AI's answer, only if it is one of the listed tickets (an invented number counts as none)."""
    wanted = (ticket or "").strip().upper()
    return next((c for c in candidates if c.ticket == wanted), None)


def higher_urgency(current: str | None, new: str | None) -> str | None:
    """A new report can make the main ticket more urgent (one "trapped" report makes the lift an emergency)."""
    if new not in URGENCY_ORDER:
        return None
    if current in URGENCY_ORDER and URGENCY_ORDER.index(current) >= URGENCY_ORDER.index(new):
        return None
    return new


def linked_chats(conn: Connection, main_id: int) -> list[int]:
    """Telegram chats of the other residents whose reports were joined to this ticket (for every update)."""
    return list(conn.execute(
        text("SELECT DISTINCT r.telegram_chat_id FROM complaints l JOIN residents r ON r.id = l.resident_id "
             "WHERE l.same_as = :c AND l.status = 'linked' AND r.telegram_chat_id IS NOT NULL"),
        {"c": main_id},
    ).scalars())


def candidates_for(complaint_id: int, complaint_type: str) -> tuple[str | None, list[Candidate]]:
    """The reporter's block and the open tickets that may be the same problem (used by the graph)."""
    with get_engine().connect() as conn:
        return reporter_block(conn, complaint_id), find_candidates(conn, complaint_id, complaint_type)


def link(conn: Connection, complaint_id: int, main_id: int, urgency: str | None, reason: str) -> bool:
    """Joins the report to the main ticket. False if the main ticket was closed or changed in the meantime."""
    main = conn.execute(
        text("SELECT status, urgency, same_as FROM complaints WHERE id = :m FOR UPDATE"), {"m": main_id}
    ).first()
    if main is None or main.status not in OPEN_FOR_LINKING or main.same_as is not None:
        return False
    conn.execute(
        text("UPDATE complaints SET status = 'linked', same_as = :m, sla_due_at = NULL WHERE id = :c"),
        {"m": main_id, "c": complaint_id},
    )
    events = [
        (complaint_id, "ai", "linked", f"Same problem as {ticket_no(main_id)}: {reason}"[:300]),
        (main_id, "ai", "also_reported", f"{ticket_no(complaint_id)}: the same problem reported again"),
    ]
    raised = higher_urgency(main.urgency, urgency)
    if raised:
        # The clock restarts at the new urgency, but never gives MORE time: a day-old "high" lift ticket that gets a
        # "trapped" report is due within 1 hour from now (LEAST skips a missing due time).
        hours = SLA_HOURS[raised]
        conn.execute(
            text("UPDATE complaints SET urgency = :u, "
                 "sla_due_at = LEAST(sla_due_at, now() + make_interval(hours => :h)) WHERE id = :m"),
            {"u": raised, "h": hours, "m": main_id},
        )
        events.append((main_id, "system", "urgency_raised",
                       f"{main.urgency} -> {raised} (from {ticket_no(complaint_id)}); due within {hours} h"))
    for target, actor, event, detail in events:
        conn.execute(
            text("INSERT INTO complaint_events (complaint_id, actor_type, event, detail) VALUES (:c, :a, :e, :d)"),
            {"c": target, "a": actor, "e": event, "d": detail},
        )
    return True
