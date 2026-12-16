"""FR-33: the resident says whether the problem is really fixed, and "not fixed" reopens the ticket.

When staff close a ticket, the bot asks "Is the problem fixed? Reply 1 = Yes / 2 = Not fixed".
- "1" (or ya / yes / sudah / selesai) saves 👍.
- "2" (or tidak / no / belum), optionally with a reason ("2 air masih bocor"), saves 👎 and reopens the ticket:
  back to Open for staff with a new due time, so they can send a contractor again.
Only the resident's own ticket that staff closed in the last FEEDBACK_DAYS days counts, and a ticket is reopened at
most MAX_REOPENS times (after that the office follows up by phone). Any other "1" or "2" is a normal message.
"""

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, text

from app.audit import audit
from app.ai.same_problem import ticket_no
from app.sla import sla_due

FEEDBACK_DAYS = 7
MAX_REOPENS = 2
REASON_LIMIT = 500

_YES = {"1", "ya", "yes", "y", "sudah", "dah", "selesai", "ok", "fixed"}
_NO = {"2", "tidak", "tak", "no", "n", "belum", "belum selesai", "not fixed"}
_NO_WITH_REASON = re.compile(r"^2\s*[.,:;\-–)]?\s+(.+)$", re.DOTALL)


def parse_feedback(message_text: str) -> tuple[bool, str | None] | None:
    """(fixed, reason) for an answer to the "is it fixed?" question, or None for any other message.
    Words are matched whole, so "Tidak ada air di unit saya" is a new complaint, not an answer."""
    words = message_text.strip()
    plain = words.lower().rstrip(".!? ")
    if plain in _YES:
        return True, None
    if plain in _NO:
        return False, None
    match = _NO_WITH_REASON.match(words)
    if match:
        return False, match.group(1).strip()[:REASON_LIMIT]
    return None


def _waiting(conn: Connection, resident_id: int) -> Any:
    """The resident's newest ticket that staff closed recently and that has no answer yet."""
    return conn.execute(
        text("SELECT id, same_as FROM complaints WHERE resident_id = :r AND status = 'closed' AND feedback IS NULL "
             "AND feedback_asked_at > now() - make_interval(days => :days) "
             "ORDER BY closed_at DESC LIMIT 1 FOR UPDATE"),
        {"r": resident_id, "days": FEEDBACK_DAYS},
    ).first()


def _event(conn: Connection, complaint_id: int, resident_id: int, event: str, detail: str | None) -> None:
    conn.execute(
        text("INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event, detail) "
             "VALUES (:c, 'resident', :r, :e, :d)"),
        {"c": complaint_id, "r": resident_id, "e": event, "d": detail},
    )


def record_feedback(conn: Connection, resident_id: int, fixed: bool, reason: str | None) -> tuple[str, int] | None:
    """Saves the answer. Returns (what happened, the ticket it is about), or None when no ticket waits for an answer.
    What happened: "fixed", "reopened", "already_open" (someone else reopened it) or "limit" (reopened too often)."""
    row = _waiting(conn, resident_id)
    if row is None:
        return None
    answer = "fixed" if fixed else "not_fixed"
    conn.execute(text("UPDATE complaints SET feedback = :f, feedback_at = now() WHERE id = :c"),
                 {"f": answer, "c": row.id})
    _event(conn, row.id, resident_id, f"feedback_{answer}", reason)
    audit(conn, "resident", resident_id, f"feedback_{answer}", f"complaint:{row.id}")
    if fixed:
        return "fixed", row.id

    main_id = row.same_as or row.id  # FR-30: a joined report reopens the ticket it was joined to
    main = conn.execute(
        text("SELECT status, urgency, reopened_count FROM complaints WHERE id = :c FOR UPDATE"), {"c": main_id}
    ).first()
    if row.same_as:  # the resident gets every update of the main ticket again
        conn.execute(text("UPDATE complaints SET status = 'linked', closed_at = NULL WHERE id = :c"), {"c": row.id})
    if main.status != "closed":
        return "already_open", main_id
    if main.reopened_count >= MAX_REOPENS:
        if main_id != row.id:
            _event(conn, main_id, resident_id, "feedback_not_fixed", reason)
        return "limit", main_id
    conn.execute(
        text("UPDATE complaints SET status = 'open', route = 'staff', closed_at = NULL, sla_due_at = :due, "
             "reopened_count = reopened_count + 1, "
             "route_reasons = array_append(COALESCE(route_reasons, '{}'), 'Resident said not fixed: reopened') "
             "WHERE id = :c"),
        {"due": sla_due(datetime.now(UTC), main.urgency), "c": main_id},
    )
    _event(conn, main_id, resident_id, "reopened", None if main_id == row.id else f"From {ticket_no(row.id)}")
    audit(conn, "resident", resident_id, "reopen", f"complaint:{main_id}")
    return "reopened", main_id
