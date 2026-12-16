"""Due times (SLA) and queue order for the staff monitoring screen (docs/WORKFLOWS.md, section 3).

The hours are mock targets for the demo. Change them here (or move them to settings) if the JMB wants others.
"""

from datetime import datetime, timedelta

SLA_HOURS: dict[str, int] = {"emergency": 1, "high": 24, "normal": 72, "low": 168}
DEFAULT_URGENCY = "normal"  # used when the AI has not sorted the ticket yet

FINISHED_STATUSES = {"auto_replied", "closed", "rejected", "linked"}  # linked: the main ticket has the due time


def sla_due(created_at: datetime, urgency: str | None) -> datetime:
    hours = SLA_HOURS.get(urgency or DEFAULT_URGENCY, SLA_HOURS[DEFAULT_URGENCY])
    return created_at + timedelta(hours=hours)


def due_time(created_at: datetime, urgency: str | None, stored: datetime | None = None) -> datetime:
    """The ticket's due time: the saved one (complaints.sla_due_at) if there is one, else worked out from the urgency.

    The saved time matters when the clock restarts after the report was made: a resident's /staff request, or a
    joined report that raised the urgency (a "trapped" report makes a day-old lift ticket due within 1 hour).
    """
    return stored if stored is not None else sla_due(created_at, urgency)


def is_overdue(created_at: datetime, urgency: str | None, status: str, now: datetime,
               due: datetime | None = None) -> bool:
    if status in FINISHED_STATUSES:
        return False
    return now > due_time(created_at, urgency, due)


def due_sql(alias: str = "c") -> str:
    """The same due time as due_time(), as SQL, so the database can sort and page the queue (no user input here)."""
    hours = " ".join(f"WHEN '{level}' THEN {h}" for level, h in SLA_HOURS.items())
    return (f"COALESCE({alias}.sla_due_at, {alias}.created_at + make_interval(hours => "
            f"CASE {alias}.urgency {hours} ELSE {SLA_HOURS[DEFAULT_URGENCY]} END))")


def overdue_sql(alias: str = "c") -> str:
    finished = ", ".join(f"'{s}'" for s in sorted(FINISHED_STATUSES))
    return f"({alias}.status NOT IN ({finished}) AND {due_sql(alias)} < now())"


def queue_order_sql(alias: str = "c") -> str:
    """queue_sort_key() in SQL: emergencies, then overdue, then the soonest due time; the ticket id breaks ties."""
    return (f"({alias}.urgency IS DISTINCT FROM 'emergency'), NOT {overdue_sql(alias)}, {due_sql(alias)}, "
            f"{alias}.id")


def queue_sort_key(created_at: datetime, urgency: str | None, status: str, now: datetime,
                   due: datetime | None = None) -> tuple:
    """Emergencies first, then overdue tickets, then the soonest due time."""
    return (
        urgency != "emergency",
        not is_overdue(created_at, urgency, status, now, due),
        due_time(created_at, urgency, due),
    )
