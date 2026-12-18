"""Staff and admin: maintenance fees (FR-40) and billing reminders (FR-41). See app/fees.py."""

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.fees import MALAYSIA_TIME, invoice_rows, issue, money, month, run_reminders, settings, summary
from app.properties import access_by, current_property
from app.routers.stats import _cell

staff_only = require_roles("staff", "admin")
admin_only = require_roles("admin")
router = APIRouter(prefix="/fees", tags=["fees"], dependencies=[Depends(staff_only), Depends(access_by(
    "invoice_id", "SELECT u.property_id FROM fee_invoices i JOIN units u ON u.id = i.unit_id WHERE i.id = :i"))])  # FR-44

PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
FeeStatus = Literal["paid", "partial", "unpaid"]
Block = Annotated[str, StringConstraints(pattern=r"^[A-Z]$")]  # a block or, in landed estates, a street


def _period(value: str) -> date:
    if not PERIOD.match(value):
        raise HTTPException(status_code=422, detail="Use a month like 2026-12.")
    return month(value)


def _json(row: dict[str, Any]) -> dict[str, Any]:
    return {k: (f"{v:.2f}" if isinstance(v, Decimal) else v) for k, v in row.items()}


class IssueIn(BaseModel):
    period: str = Field(description="2026-12")


@router.post("/issue")
def issue_invoices(body: IssueIn, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only),
                   property_id: int = Depends(current_property)) -> dict:
    """One invoice per unit for the month, at the monthly fee. Units that already have one are skipped."""
    period = _period(body.period)
    made = issue(conn, period, user.id, property_id)
    audit(conn, user.role, user.id, "issue_fee_invoices", f"period:{period:%Y-%m}")
    return {"period": f"{period:%Y-%m}", "invoices_made": made}


@router.get("/summary")
def fee_summary(period: str, conn: Connection = Depends(get_db), property_id: int = Depends(current_property)) -> dict[str, Any]:
    """Billed, collected and outstanding for the month, also per block (paid / partly paid / unpaid units)."""
    rows = invoice_rows(conn, _period(period), property_id)
    blocks = sorted({r["block"] for r in rows})
    return _json({"period": period, **summary(rows), "settings": _json(settings(conn, property_id).__dict__),
                  "by_block": [_json({"block": b, **summary([r for r in rows if r["block"] == b])}) for b in blocks]})


@router.get("/invoices")
def list_invoices(period: str, status: FeeStatus | None = None, block: Block | None = None,
                  q: str | None = Query(default=None, max_length=10), page: int = Query(default=1, ge=1),
                  page_size: int = Query(default=25, ge=1, le=100), conn: Connection = Depends(get_db),
                  user: CurrentUser = Depends(staff_only), property_id: int = Depends(current_property)) -> dict[str, Any]:
    rows = [r for r in invoice_rows(conn, _period(period), property_id)
            if (not status or r["status"] == status) and (not block or r["block"] == block)
            and (not q or q.strip().upper() in r["unit"])]
    start = (page - 1) * page_size
    audit(conn, user.role, user.id, "view_fee_invoices", f"period:{period}")
    return {"items": [_json(r) for r in rows[start:start + page_size]], "total": len(rows), "page": page,
            "page_size": page_size}


class PaymentIn(BaseModel):
    amount_rm: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    paid_on: date
    method: Literal["cash", "transfer", "cheque", "card"]
    reference: str | None = Field(default=None, max_length=60)


@router.post("/invoices/{invoice_id}/payments")
def record_payment(invoice_id: int, body: PaymentIn, user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """Records money the office received. More than the balance is refused (no overpayment by mistake)."""
    with get_engine().begin() as conn:  # committed before the answer: the list reloads right away
        found = conn.execute(text("SELECT id FROM fee_invoices WHERE id = :i FOR UPDATE"), {"i": invoice_id}).first()
        if found is None:
            raise HTTPException(status_code=404, detail="Invoice not found.")
        if body.paid_on > datetime.now(MALAYSIA_TIME).date():
            raise HTTPException(status_code=422, detail="The payment date cannot be in the future.")
        period = conn.execute(text("SELECT period FROM fee_invoices WHERE id = :i"), {"i": invoice_id}).scalar_one()
        before = next(r for r in invoice_rows(conn, period) if r["id"] == invoice_id)
        if money(body.amount_rm) > before["balance_rm"]:
            raise HTTPException(status_code=422, detail=f"The balance is only RM {before['balance_rm']:.2f}.")
        conn.execute(text("INSERT INTO fee_payments (invoice_id, amount_rm, paid_on, method, reference, recorded_by) "
                          "VALUES (:i, :a, :d, :m, :r, :u)"),
                     {"i": invoice_id, "a": money(body.amount_rm), "d": body.paid_on, "m": body.method,
                      "r": (body.reference or "").strip() or None, "u": user.id})
        audit(conn, user.role, user.id, "record_fee_payment", f"invoice:{invoice_id}")
        after = next(r for r in invoice_rows(conn, period) if r["id"] == invoice_id)
    return _json(after)


class BillingEmailIn(BaseModel):
    billing_email: str | None = Field(default=None, max_length=255)

    @field_validator("billing_email")
    @classmethod
    def valid(cls, value: str | None) -> str | None:
        value = (value or "").strip().lower() or None
        if value and not EMAIL.match(value):
            raise ValueError("Enter a valid email address.")
        return value


@router.post("/units/{unit_no}/billing-email")
def set_billing_email(unit_no: str, body: BillingEmailIn, property_id: int = Depends(current_property),
                      conn: Connection = Depends(get_db),
                      user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """Where this unit's fee reminders go (the owner's address, given to the office). Empty = no reminders."""
    found = conn.execute(text("UPDATE units SET billing_email = :e WHERE unit_no = :u AND property_id = :p "
                              "RETURNING unit_no"),
                         {"e": body.billing_email, "u": unit_no.strip().upper(), "p": property_id}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Unit not found.")
    audit(conn, user.role, user.id, "set_billing_email", f"unit:{found}")
    return {"unit": found, "billing_email": body.billing_email}


class SettingsIn(BaseModel):
    monthly_fee_rm: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    reminder_day: int = Field(ge=1, le=28)
    cutoff_day: int = Field(ge=1, le=28)
    followup_hour: int = Field(ge=0, le=23)


@router.post("/settings")
def save_settings(body: SettingsIn, conn: Connection = Depends(get_db), user: CurrentUser = Depends(admin_only),
                  property_id: int = Depends(current_property)) -> dict:
    """Admin only. The cutoff is at most the 28th, so the follow-up day exists in every month."""
    if body.reminder_day > body.cutoff_day:
        raise HTTPException(status_code=422, detail="The reminder must come on or before the cutoff day.")
    conn.execute(text("UPDATE fee_settings SET monthly_fee_rm = :f, reminder_day = :r, cutoff_day = :c, "
                      "followup_hour = :h WHERE property_id = :p"),
                 {"f": money(body.monthly_fee_rm), "r": body.reminder_day, "c": body.cutoff_day, "h": body.followup_hour,
                  "p": property_id})
    audit(conn, user.role, user.id, "save_fee_settings", None)
    return _json(settings(conn, property_id).__dict__)


@router.post("/remind")
async def remind_now(user: CurrentUser = Depends(staff_only)) -> dict[str, int]:
    """Sends the reminders that are due now (the backend also checks every 5 minutes). Never twice per invoice."""
    counts = await run_in_threadpool(run_reminders)
    with get_engine().begin() as conn:
        audit(conn, user.role, user.id, "run_fee_reminders", None)
    return counts


@router.get("/export.csv")
def export_csv(period: str, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only),
               property_id: int = Depends(current_property)) -> Response:
    """The collection report for the month: totals per block, then every unit (no names or emails)."""
    month_start = _period(period)
    rows = invoice_rows(conn, month_start, property_id)
    buffer = io.StringIO()
    out = csv.writer(buffer)
    out.writerow(["HuniOne – maintenance fee collection", f"{month_start:%B %Y}"])
    out.writerow(["Block", "Units billed", "Billed (RM)", "Collected (RM)", "Outstanding (RM)", "Collection rate (%)",
                  "Paid", "Partly paid", "Unpaid"])
    for block in sorted({r["block"] for r in rows}) + ["All"]:
        part = summary([r for r in rows if block == "All" or r["block"] == block])
        out.writerow([block, part["units_billed"], part["billed_rm"], part["collected_rm"], part["outstanding_rm"],
                      part["collection_rate"], part["paid"], part["partial"], part["unpaid"]])
    out.writerow([])
    out.writerow(["Unit", "Block", "Amount (RM)", "Paid (RM)", "Balance (RM)", "Status"])
    out.writerows([[_cell(r["unit"]), r["block"], r["amount_rm"], r["paid_rm"], r["balance_rm"], r["status"]]
                   for r in rows])
    audit(conn, user.role, user.id, "export_fees", f"period:{period}")
    return Response("﻿" + buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="hunione-fees-{period}.csv"'})
