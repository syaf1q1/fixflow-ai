"""Monthly maintenance fees (FR-40) and billing reminders (FR-41), improvement guide items 5 and 7.

- Staff issue the month's invoices: one per unit, at the fee in fee_settings (RM 250 by default). Issuing twice
  never makes a second invoice (one per unit and month).
- Staff record the payments they receive (cash, transfer, cheque, card); online payment is not part of this step.
  An invoice is "paid", "partial" or "unpaid" from its payments; amounts are exact decimals (RM, 2 places).
- Reminders (by email to the unit's billing email, set by staff), Malaysia time, settings in fee_settings:
    reminder_day (25th)      "due_soon" to every unit with something left to pay;
    cutoff_day (28th)        the payment cutoff;
    the day after, at followup_hour (8 AM) "overdue" with the remaining balance.
  The balance is read again just before each email, so a unit that paid at 7:59 gets nothing at 8:00. Each kind is
  sent once per invoice (fee_reminders); a failed email is kept as "failed" and tried again on the next run.
  The cutoff is at most the 28th, so the follow-up day exists in every month (also February).
The reminder check runs with the 5-minute check (app/job_reminders.py).
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, text

from app.audit import audit
from app.mailer import can_deliver, layout, send_email

MALAYSIA_TIME = timezone(timedelta(hours=8))
CENT = Decimal("0.01")

# Each invoice with what was paid and what is left (one query for the list, the summary, the CSV and reminders).
INVOICES_SQL = """
SELECT i.id, i.period, i.amount_rm, u.unit_no, u.block, u.billing_email,
       COALESCE((SELECT sum(p.amount_rm) FROM fee_payments p WHERE p.invoice_id = i.id), 0) AS paid_rm
FROM fee_invoices i JOIN units u ON u.id = i.unit_id
"""


def money(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(CENT)


def status_of(amount: Decimal, paid: Decimal) -> str:
    if paid >= amount:
        return "paid"
    return "partial" if paid > 0 else "unpaid"


def month(value: str | date) -> date:
    """'2026-12' (or any date in it) -> 2026-12-01."""
    if isinstance(value, date):
        return value.replace(day=1)
    year, number = value.split("-")[:2]
    return date(int(year), int(number), 1)


@dataclass(frozen=True)
class Settings:
    monthly_fee_rm: Decimal
    reminder_day: int
    cutoff_day: int
    followup_hour: int


def settings(conn: Connection, property_id: int = 1) -> Settings:
    """The fee rules of one property (FR-44: every property has its own row)."""
    row = conn.execute(text("SELECT monthly_fee_rm, reminder_day, cutoff_day, followup_hour FROM fee_settings "
                            "WHERE property_id = :p"), {"p": property_id}).first()
    return Settings(money(row.monthly_fee_rm), row.reminder_day, row.cutoff_day, row.followup_hour)


def issue(conn: Connection, period: date, user_id: int | None, property_id: int = 1) -> int:
    """One invoice per unit for the month (units that already have one are skipped). Returns how many were made."""
    fee = settings(conn, property_id).monthly_fee_rm
    made = conn.execute(text(
        "INSERT INTO fee_invoices (unit_id, period, amount_rm, issued_by) SELECT id, :p, :a, :u FROM units "
        "WHERE property_id = :prop ON CONFLICT (unit_id, period) DO NOTHING RETURNING id"),
        {"p": period, "a": fee, "u": user_id, "prop": property_id}).all()
    return len(made)


def invoice_rows(conn: Connection, period: date, property_id: int | None = None) -> list[dict[str, Any]]:
    """The month's invoices of one property (or of all, for a single invoice looked up by id)."""
    rows = conn.execute(text(INVOICES_SQL + " WHERE i.period = :p AND (CAST(:prop AS int) IS NULL OR u.property_id = :prop) "
                             "ORDER BY u.unit_no"), {"p": period, "prop": property_id}).mappings().all()
    out = []
    for r in rows:
        amount, paid = money(r["amount_rm"]), money(r["paid_rm"])
        out.append({"id": r["id"], "unit": r["unit_no"], "block": r["block"], "billing_email": r["billing_email"],
                    "amount_rm": amount, "paid_rm": paid, "balance_rm": max(amount - paid, Decimal("0.00")),
                    "status": status_of(amount, paid)})
    return out


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    billed = sum((r["amount_rm"] for r in rows), Decimal("0.00"))
    collected = sum((min(r["paid_rm"], r["amount_rm"]) for r in rows), Decimal("0.00"))
    outstanding = billed - collected
    counts = {s: sum(r["status"] == s for r in rows) for s in ("paid", "partial", "unpaid")}
    return {"units_billed": len(rows), "billed_rm": billed, "collected_rm": collected, "outstanding_rm": outstanding,
            "collection_rate": round(100 * collected / billed) if billed else None, **counts}


# ---- reminders (FR-41) ----

def reminder_kinds(period: date, now: datetime, rules: Settings) -> list[str]:
    """Which reminders are due for this month's invoices at `now` (Malaysia time)."""
    local = now.astimezone(MALAYSIA_TIME)
    kinds = []
    if local.date() >= period.replace(day=rules.reminder_day):
        kinds.append("due_soon")
    followup = datetime.combine(period.replace(day=rules.cutoff_day) + timedelta(days=1),
                                datetime.min.time(), MALAYSIA_TIME) + timedelta(hours=rules.followup_hour)
    if local >= followup:
        kinds = ["overdue"]  # after the cutoff only the overdue notice makes sense
    return kinds


def send_fee_email(to: str, kind: str, unit: str, period: date, balance: Decimal, cutoff: date) -> None:
    month_name = f"{period:%B %Y}"
    if kind == "due_soon":
        title = f"Maintenance fee for {month_name}"
        lines = [f"This is a reminder that the maintenance fee for unit {unit} is due by {cutoff:%d %B %Y}."]
    else:
        title = f"Maintenance fee for {month_name} is overdue"
        lines = [f"The payment cutoff was {cutoff:%d %B %Y}. Please pay the remaining balance for unit {unit}."]
    body, html = layout(title, lines, [("Unit", unit), ("Month", month_name), ("Balance", f"RM {balance:,.2f}")],
                        tone="overdue" if kind == "overdue" else None,
                        after=["Already paid? Please send the receipt to the management office."])
    send_email(to, f"HuniOne: {title}", body, html)


def run_reminders(now: datetime | None = None, only: list[int] | None = None) -> dict[str, int]:
    """Sends the reminders that are due now for every month with invoices. Returns counts.
    only: just these invoice ids (the tests use it, so they never touch real invoices)."""
    from app.db import get_engine  # here, so importing this module never needs a database

    now = now or datetime.now(timezone.utc)
    counts = {"sent": 0, "failed": 0, "no_email": 0}
    with get_engine().begin() as conn:  # FR-44: every property has its own reminder days
        months = conn.execute(text(
            "SELECT DISTINCT i.period, u.property_id FROM fee_invoices i JOIN units u ON u.id = i.unit_id "
            "WHERE i.period <= :today AND (CAST(:only AS int[]) IS NULL OR i.id = ANY(CAST(:only AS int[])))"),
            {"today": now.astimezone(MALAYSIA_TIME).date(), "only": only}).all()
        rules_of = {m.property_id: settings(conn, m.property_id) for m in months}
    for period, property_id in months:
        rules = rules_of[property_id]
        for kind in reminder_kinds(period, now, rules):
            with get_engine().begin() as conn:  # one month and kind at a time, balances read again here
                rows = conn.execute(text(
                    INVOICES_SQL + " WHERE i.period = :p AND u.property_id = :prop "
                    "AND (CAST(:only AS int[]) IS NULL OR i.id = ANY(CAST(:only AS int[]))) "
                    "AND NOT EXISTS (SELECT 1 FROM fee_reminders r WHERE r.invoice_id = i.id AND r.kind = :k "
                    "AND r.status = 'sent') ORDER BY i.id FOR UPDATE OF i SKIP LOCKED"),
                    {"p": period, "k": kind, "only": only, "prop": property_id}).mappings().all()
                for r in rows:
                    balance = money(r["amount_rm"]) - money(r["paid_rm"])
                    if balance <= 0:
                        continue  # settled: nothing to remind
                    address = r["billing_email"]
                    if not address or not can_deliver(address):
                        counts["no_email"] += 1
                        continue
                    try:
                        send_fee_email(address, kind, r["unit_no"], period, balance,
                                       period.replace(day=rules.cutoff_day))
                        result = "sent"
                    except Exception:  # noqa: BLE001 - SMTP down: keep it as failed and try again next run
                        result = "failed"
                    counts[result] += 1
                    conn.execute(text(
                        "INSERT INTO fee_reminders (invoice_id, kind, status, balance_rm, sent_to) "
                        "VALUES (:i, :k, :s, :b, :t) ON CONFLICT (invoice_id, kind) DO UPDATE SET status = :s, "
                        "balance_rm = :b, sent_to = :t, attempts = fee_reminders.attempts + 1, updated_at = now()"),
                        {"i": r["id"], "k": kind, "s": result, "b": balance, "t": address})
                    audit(conn, "system", None, f"fee_reminder_{result}", f"invoice:{r['id']}")
    return counts
