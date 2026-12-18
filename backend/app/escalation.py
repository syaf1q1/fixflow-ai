"""Responsible staff and escalation (FR-37, improvement guide item 4).

- Every ticket can have ONE responsible staff member (complaints.owner_id). They stay responsible while a
  contractor works, so the office always knows who follows the case up.
- Escalation tells the managers (admin accounts) about a ticket, once: by hand from the ticket page (with a reason),
  or automatically when an open ticket passes its due time (checked with the job reminder, app/job_reminders.py).
  complaints.escalated_at makes sure the automatic one is sent only once. Every escalation is in the ticket timeline
  with the reason, who was told and when.
Emails never contain resident names, units or Telegram ids.
"""

from sqlalchemy import Connection, text

from app import notifications
from app.audit import audit
from app.job_emails import send_quietly, ticket_page
from app.mailer import can_deliver, layout, send_email
from app.sla import overdue_sql


def ticket_no(complaint_id: int) -> str:
    return f"FF-{complaint_id:06d}"


def manager_addresses(conn: Connection, complaint_id: int) -> list[tuple[int, str]]:
    """Who is told: the JMB admins of the ticket's property and the management company (FR-45), verified and
    reachable by mail."""
    rows = conn.execute(text(
        "SELECT s.id, s.email FROM staff_users s, complaints c WHERE c.id = :c AND s.email_verified "
        "AND (s.role = 'manager' OR (s.role = 'admin' AND EXISTS (SELECT 1 FROM property_access a "
        "WHERE a.staff_id = s.id AND a.property_id = c.property_id))) ORDER BY s.role, s.id"), {"c": complaint_id}).all()
    return [(r.id, r.email) for r in rows if can_deliver(r.email)]


def send_escalation_email(to: str, ticket: str, reason: str, owner: str | None, link: str) -> None:
    rows = [("Ticket", ticket), ("Reason", reason),
            ("Responsible staff", owner or "Nobody yet – please assign someone")]
    body, html = layout(f"Escalated: {ticket}", ["A ticket needs a manager's attention."], rows,
                        ("Open the ticket", link), tone="overdue")
    send_email(to, f"HuniOne: {ticket} escalated", body, html)


def send_owner_email(to: str, ticket: str, by: str, link: str) -> None:
    body, html = layout(f"You are responsible for {ticket}", [f"{by} made you the responsible staff member."],
                        [("Ticket", ticket)], ("Open the ticket", link))
    send_email(to, f"HuniOne: you are responsible for {ticket}", body, html)


def escalate(conn: Connection, complaint_id: int, reason: str, actor_type: str, actor_id: int | None) -> list[tuple]:
    """Records the escalation (timeline + audit) and returns the emails to send AFTER the transaction."""
    owner = conn.execute(
        text("SELECT s.email FROM complaints c LEFT JOIN staff_users s ON s.id = c.owner_id WHERE c.id = :c"),
        {"c": complaint_id},
    ).scalar()
    managers = manager_addresses(conn, complaint_id)
    told = ", ".join(email for _, email in managers) or "no manager email available"
    conn.execute(text("UPDATE complaints SET escalated_at = now() WHERE id = :c"), {"c": complaint_id})
    conn.execute(
        text("INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event, detail) "
             "VALUES (:c, :t, :a, 'escalated', :d)"),
        {"c": complaint_id, "t": actor_type, "a": actor_id, "d": f"{reason} – told: {told}"},
    )
    audit(conn, actor_type, actor_id, "escalate", f"complaint:{complaint_id}")
    place = conn.execute(text("SELECT c.property_id, p.name FROM complaints c JOIN properties p ON p.id = c.property_id "
                              "WHERE c.id = :c"), {"c": complaint_id}).one_or_none()
    if place:  # FR-57: the HQ notification centre
        notifications.add(conn, place.property_id, "escalated", f"{place.name}: {ticket_no(complaint_id)} escalated",
                          reason, f"/complaints/{complaint_id}")
    details = {"ticket": ticket_no(complaint_id), "reason": reason, "owner": owner, "link": ticket_page(complaint_id)}
    return [(email, details) for _, email in managers]


def send_all(emails: list[tuple]) -> None:
    for address, details in emails:
        send_quietly(send_escalation_email, address, **details)


_DUE_SQL = f"""
SELECT c.id, c.owner_id FROM complaints c
WHERE c.escalated_at IS NULL AND {overdue_sql()}
  AND (CAST(:only AS int[]) IS NULL OR c.id = ANY(CAST(:only AS int[])))
ORDER BY c.id
FOR UPDATE OF c SKIP LOCKED
"""


def escalate_overdue(only: list[int] | None = None) -> int:
    """The automatic rule: every open ticket past its due time is escalated ONCE. Returns how many.
    only: check just these ticket ids (the tests use it, so they never touch real tickets)."""
    from app.db import get_engine  # here, so importing this module never needs a database

    emails: list[tuple] = []
    with get_engine().begin() as conn:  # marked before any email goes out: never twice
        rows = conn.execute(text(_DUE_SQL), {"only": only}).all()
        for row in rows:
            reason = "Overdue and nobody is responsible" if row.owner_id is None else "Overdue"
            emails += escalate(conn, row.id, reason, "system", None)
    send_all(emails)
    return len(rows)

