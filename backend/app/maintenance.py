"""Scheduled preventive maintenance (FR-39, improvement guide item 8).

Each asset (pool, lift, gym, water tank ...) has a JMB panel contractor, a checklist and an interval in days. When
its next service date arrives, the scheduler makes ONE visit: a ticket (source "schedule", no resident) with a job
for the asset's contractor, so the normal flow is reused: Accept job -> Start work -> Mark as done (note, photo) ->
staff check and close. The contractor gets the usual "new job" email; the checklist is the job note.
maintenance_visits has one row per asset and date, so running the scheduler twice never makes a second visit.
The next service date moves on by the interval. A visit still open after its date is "late"; one never closed when
the following visit is made is "missed". The scheduler runs with the 5-minute check (app/job_reminders.py).
"""

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from app.audit import audit
from app.job_emails import contractor_addresses, send_new_job_email, send_quietly

MALAYSIA_TIME = timezone(timedelta(hours=8))
# What kind of ticket each asset category makes (for the board, the Stats page and the contractor list).
CATEGORY_TYPE = {"pool": "facilities", "gym": "facilities", "lift": "lift", "landscaping": "facilities",
                 "cleaning": "cleanliness", "water_tank": "plumbing", "electrical": "electrical", "other": "other"}
CATEGORY_LABELS = {"pool": "Swimming pool", "gym": "Gym equipment", "lift": "Lift", "landscaping": "Landscaping",
                   "cleaning": "Common-area cleaning", "water_tank": "Water tank", "electrical": "Electrical",
                   "other": "Other"}


def today() -> date:
    return datetime.now(MALAYSIA_TIME).date()


def end_of(day: date) -> datetime:
    """The visit is due by the end of its day (Malaysia time)."""
    return datetime.combine(day + timedelta(days=1), datetime.min.time(), MALAYSIA_TIME)


def job_note(asset: Any) -> str:
    tasks = [line.strip() for line in asset.checklist.splitlines() if line.strip()]
    return (f"Scheduled service: {asset.name} at {asset.location}.\nChecklist:\n"
            + "\n".join(f"- {task}" for task in tasks))[:1900]


def make_visit(conn: Connection, asset: Any, due: date) -> tuple[int, list[str]] | None:
    """Creates the visit for one date, or nothing if it already exists. Returns (ticket id, contractor emails)."""
    note = job_note(asset)
    complaint_id = conn.execute(text(
        "INSERT INTO complaints (resident_id, unit_id, source, text, complaint_type, urgency, location, request_type, "
        "route, route_reasons, status, sla_due_at, job_note, asset_id, created_at, property_id) "
        "VALUES (NULL, NULL, 'schedule', :t, :k, 'normal', 'common_area', 'report_problem', 'staff', "
        "ARRAY['Scheduled maintenance'], 'assigned', :due, :note, :a, now(), :p) RETURNING id"),
        {"t": note, "k": CATEGORY_TYPE[asset.category], "due": end_of(due), "note": note, "a": asset.id,
         "p": asset.property_id},  # FR-44: the visit belongs to the asset's property
    ).scalar_one()
    added = conn.execute(text(
        "INSERT INTO maintenance_visits (asset_id, due_date, complaint_id) VALUES (:a, :d, :c) "
        "ON CONFLICT (asset_id, due_date) DO NOTHING RETURNING id"),
        {"a": asset.id, "d": due, "c": complaint_id},
    ).scalar()
    if added is None:  # made by another run a moment ago: undo this ticket
        conn.execute(text("DELETE FROM complaints WHERE id = :c"), {"c": complaint_id})
        return None
    conn.execute(text("INSERT INTO jobs (complaint_id, company_id, assigned_by) VALUES (:c, :co, :u)"),
                 {"c": complaint_id, "co": asset.company_id, "u": asset.created_by})
    conn.execute(text("INSERT INTO complaint_events (complaint_id, actor_type, event, detail) "
                      "VALUES (:c, 'system', 'scheduled', :d)"),
                 {"c": complaint_id, "d": f"{asset.name} – due {due:%d %b %Y}"})
    audit(conn, "system", None, "maintenance_visit", f"asset:{asset.id}")
    return complaint_id, contractor_addresses(conn, asset.company_id)


def run_schedule(on: date | None = None, only: list[int] | None = None) -> int:
    """Makes every visit that is due (next_due on or before `on`) and moves next_due on. Returns how many visits.
    An asset that was off for a while gets one visit now, not one for every missed interval.
    only: just these asset ids (the tests use it, so they never touch real assets)."""
    from app.db import get_engine  # here, so importing this module never needs a database

    on = on or today()
    emails: list[tuple[str, dict[str, str]]] = []
    made = 0
    with get_engine().begin() as conn:
        assets = conn.execute(text(
            "SELECT a.*, cc.name AS company FROM assets a JOIN contractor_companies cc ON cc.id = a.company_id "
            "WHERE a.active AND a.next_due <= :on AND (CAST(:only AS int[]) IS NULL OR a.id = ANY(CAST(:only AS int[]))) "
            "ORDER BY a.id FOR UPDATE OF a SKIP LOCKED"),
            {"on": on, "only": only},
        ).all()
        for asset in assets:
            due = asset.next_due
            result = make_visit(conn, asset, due)
            next_due = due + timedelta(days=asset.interval_days)
            while next_due <= on:  # do not pile up visits for a long break
                next_due += timedelta(days=asset.interval_days)
            conn.execute(text("UPDATE assets SET next_due = :n WHERE id = :a"), {"n": next_due, "a": asset.id})
            if result:
                made += 1
                complaint_id, addresses = result
                details = {"ticket": f"FF-{complaint_id:06d}", "job_type": CATEGORY_LABELS[asset.category],
                           "urgency": "normal", "where": asset.location,
                           "due": f"{due:%d %b %Y} (scheduled service)"}
                emails += [(address, details) for address in addresses]
    for address, details in emails:
        send_quietly(send_new_job_email, address, **details)
    return made
