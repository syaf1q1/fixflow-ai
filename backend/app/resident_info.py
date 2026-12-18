"""What a resident can ask the bot besides complaints and bookings (FR-49): /fees, /announcements, /contact.
Each answer is only for the resident's own unit and property. Services the property switched off are refused."""

from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, text

from app.catalogue import service_enabled
from app.fees import INVOICES_SQL, MALAYSIA_TIME, money
from app.holidays import closed_note

DEFAULT_GUARDHOUSE = "03-0000 0000"
ANNOUNCEMENTS_SHOWN = 5

MESSAGES = {
    "service_off": ("Perkhidmatan ini tidak ditawarkan di {property}. Hubungi pejabat: /contact\n"
                    "This service is not offered at {property}. Contact the office: /contact"),
    "fees_none": "Tiada bil tertunggak untuk {unit}. Terima kasih! / Nothing outstanding for {unit}. Thank you!",
    "fees_head": "Baki yuran / Fee balance – {unit}:",
    "fees_pay": ("Bayar di pejabat atau pindahan bank; pejabat merekod bayaran anda.\n"
                 "Pay at the office or by bank transfer; the office records your payment."),
    "announcements_none": "Tiada pengumuman / No announcements yet.",
}


def property_of(conn: Connection, resident: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute(text(
        "SELECT p.id, p.name, p.guardhouse_phone, p.office_phone, p.office_email, p.office_hours "
        "FROM units u JOIN properties p ON p.id = u.property_id WHERE u.id = :u"), {"u": resident["unit_id"]}).mappings().one()
    return dict(row)


def refuse_if_off(conn: Connection, resident: dict[str, Any], service: str) -> str | None:
    """The message to send when the resident's property does not offer this service, else None."""
    prop = property_of(conn, resident)
    if service_enabled(conn, prop["id"], service):
        return None
    return MESSAGES["service_off"].format(property=prop["name"])


def guardhouse_phone(conn: Connection, complaint_id: int) -> str:
    """The guardhouse number of the ticket's property (for emergencies)."""
    phone = conn.execute(text("SELECT p.guardhouse_phone FROM complaints c JOIN properties p ON p.id = c.property_id "
                              "WHERE c.id = :c"), {"c": complaint_id}).scalar()
    return phone or DEFAULT_GUARDHOUSE


def contact_text(conn: Connection, resident: dict[str, Any]) -> str:
    prop = property_of(conn, resident)
    lines = [f"{prop['name']}",
             f"Pengawal / Guardhouse (24 jam/hours): {prop['guardhouse_phone'] or DEFAULT_GUARDHOUSE}"]
    if prop["office_phone"]:
        lines.append(f"Pejabat / Office: {prop['office_phone']}")
    if prop["office_hours"]:
        lines.append(f"Waktu pejabat / Office hours: {prop['office_hours']}")
    if prop["office_email"]:
        lines.append(f"E-mel / Email: {prop['office_email']}")
    lines.append("Kecemasan / Emergency: 999 (Bomba / Fire 994)")
    closed = closed_note(conn, prop["id"])  # FR-56: the automatic holiday reply
    if closed:
        lines += ["", closed]
    return "\n".join(lines)


def fees_text(conn: Connection, resident: dict[str, Any]) -> str:
    """The unit's unpaid or part-paid fee bills, and the last issued water bill when the JMB bills water."""
    refused = refuse_if_off(conn, resident, "fees")
    if refused:
        return refused
    unit = conn.execute(text("SELECT unit_no FROM units WHERE id = :u"), {"u": resident["unit_id"]}).scalar_one()
    rows = conn.execute(text(INVOICES_SQL + " WHERE i.unit_id = :u ORDER BY i.period"), {"u": resident["unit_id"]}).all()
    owing = [(r.period, money(r.amount_rm) - money(r.paid_rm)) for r in rows if money(r.paid_rm) < money(r.amount_rm)]
    lines = []
    if owing:
        lines.append(MESSAGES["fees_head"].format(unit=unit))
        lines += [f"• {period:%b %Y}: RM{left:.2f}" for period, left in owing]
        lines.append(f"Jumlah / Total: RM{sum((left for _, left in owing), Decimal('0')):.2f}")
    water = None
    if service_enabled(conn, property_of(conn, resident)["id"], "water_billing"):
        water = conn.execute(text("SELECT period, consumption_m3, amount_rm FROM water_readings WHERE unit_id = :u "
                                  "AND status = 'issued' ORDER BY period DESC LIMIT 1"), {"u": resident["unit_id"]}).first()
    if water:
        lines.append(f"Bil air / Water bill {water.period:%b %Y}: {water.consumption_m3} m³ – RM{water.amount_rm:.2f}")
    if not lines:
        return MESSAGES["fees_none"].format(unit=unit)
    return "\n".join([*lines, "", MESSAGES["fees_pay"]])


def announcements_text(conn: Connection, resident: dict[str, Any]) -> str:
    prop = property_of(conn, resident)
    rows = conn.execute(text("SELECT title, body, coalesce(sent_at, created_at) AS created_at FROM announcements "
                             "WHERE property_id = :p AND sent_at IS NOT NULL ORDER BY sent_at DESC LIMIT :n"),
                        {"p": prop["id"], "n": ANNOUNCEMENTS_SHOWN}).all()
    if not rows:
        return MESSAGES["announcements_none"]
    return "\n\n".join(f"📢 {r.title} ({r.created_at.astimezone(MALAYSIA_TIME):%d %b})\n{r.body}" for r in rows)
