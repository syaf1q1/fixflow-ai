"""A property that leaves our management (FR-46): hold, export, delete.

1. Archive ("hold"): nothing is deleted; nobody can switch to the property; it can be resumed.
2. Export: one ZIP with the property's records as CSV files, to hand over to the new management (residents' names and
   contacts included, never Telegram ids). It records exported_at.
3. Delete permanently: only an archived property that was exported, and only when the manager types its code. Every
   record of the property is removed in one transaction (tickets and their timeline, AI runs, jobs, photos, residents,
   units, fees, water readings, bookings, facilities, assets, renovation applications, access and contracts). The audit
   log keeps its lines (they hold no resident details), so the deletion itself stays on record.
"""

import csv
import io
import zipfile
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from app.photos import delete_photo

# (file name, query) – the property id is :p. No Telegram ids; residents appear by unit only.
EXPORTS = [
    ("property.csv", "SELECT code, name, kind, address, active, archived_at, created_at FROM properties WHERE id = :p"),
    ("units.csv", "SELECT unit_no, block, billing_email FROM units WHERE property_id = :p ORDER BY unit_no"),
    ("residents.csv", "SELECT u.unit_no, r.full_name, r.occupant, r.email, '+' || r.phone AS phone, r.created_at AS added_at, "
                      "r.email_verified_at, r.moved_out_at FROM resident_profiles r JOIN units u ON u.id = r.unit_id "
                      "WHERE u.property_id = :p ORDER BY u.unit_no, r.full_name"),
    ("telegram_residents.csv", "SELECT u.unit_no, r.created_at AS registered_at, r.left_at FROM residents r "
                               "JOIN units u ON u.id = r.unit_id WHERE u.property_id = :p ORDER BY u.unit_no"),
    ("tickets.csv", "SELECT 'FF-' || lpad(c.id::text, 6, '0') AS ticket, c.created_at, c.source, u.unit_no, "
                    "c.complaint_type, c.urgency, c.location, c.route, c.status, c.closed_at, c.feedback, c.text "
                    "FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
                    "LEFT JOIN units u ON u.id = COALESCE(r.unit_id, c.unit_id) WHERE c.property_id = :p ORDER BY c.id"),
    ("jobs.csv", "SELECT 'FF-' || lpad(j.complaint_id::text, 6, '0') AS ticket, cc.name AS company, j.status, "
                 "j.contractor_note, j.updated_at FROM jobs j JOIN complaints c ON c.id = j.complaint_id "
                 "JOIN contractor_companies cc ON cc.id = j.company_id WHERE c.property_id = :p ORDER BY j.id"),
    ("fee_invoices.csv", "SELECT u.unit_no, i.period, i.amount_rm, COALESCE((SELECT sum(x.amount_rm) FROM fee_payments x "
                         "WHERE x.invoice_id = i.id), 0) AS paid_rm FROM fee_invoices i JOIN units u ON u.id = i.unit_id "
                         "WHERE u.property_id = :p ORDER BY i.period, u.unit_no"),
    ("fee_payments.csv", "SELECT u.unit_no, i.period, x.amount_rm, x.paid_on, x.method, x.reference FROM fee_payments x "
                         "JOIN fee_invoices i ON i.id = x.invoice_id JOIN units u ON u.id = i.unit_id "
                         "WHERE u.property_id = :p ORDER BY x.paid_on"),
    ("water_readings.csv", "SELECT u.unit_no, w.period, w.previous_m3, w.current_m3, w.consumption_m3, w.amount_rm, "
                           "w.status FROM water_readings w JOIN units u ON u.id = w.unit_id WHERE u.property_id = :p "
                           "ORDER BY w.period, u.unit_no"),
    ("bookings.csv", "SELECT 'BK-' || lpad(b.id::text, 6, '0') AS booking, f.name AS facility, u.unit_no, b.starts_at, "
                     "b.ends_at, b.status FROM bookings b JOIN facilities f ON f.id = b.facility_id "
                     "JOIN residents r ON r.id = b.resident_id JOIN units u ON u.id = r.unit_id "
                     "WHERE f.property_id = :p ORDER BY b.starts_at"),
    ("assets.csv", "SELECT a.name, a.location, a.category, cc.name AS company, a.interval_days, a.next_due, a.active "
                   "FROM assets a JOIN contractor_companies cc ON cc.id = a.company_id WHERE a.property_id = :p"),
    ("renovations.csv", "SELECT 'RN-' || lpad(a.id::text, 6, '0') AS application, u.unit_no, a.work_description, "
                        "a.contractor_company, a.start_date, a.end_date, a.status, a.permit_no FROM renovation_applications a "
                        "JOIN units u ON u.id = a.unit_id WHERE u.property_id = :p ORDER BY a.id"),
]


def export_zip(conn: Connection, property_id: int) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, sql in EXPORTS:
            result = conn.execute(text(sql), {"p": property_id})
            out = io.StringIO()
            writer = csv.writer(out)
            writer.writerow(result.keys())
            writer.writerows([["" if v is None else v for v in row] for row in result])
            archive.writestr(name, "﻿" + out.getvalue())
    conn.execute(text("UPDATE properties SET exported_at = :t WHERE id = :p"), {"t": datetime.now().astimezone(),
                                                                              "p": property_id})
    return buffer.getvalue()


# Order matters: children first. :p is the property; complaint and unit ids are worked out by the sub-selects.
_TICKETS = "SELECT id FROM complaints WHERE property_id = :p"
_UNITS = "SELECT id FROM units WHERE property_id = :p"
_RESIDENTS = f"SELECT id FROM residents WHERE unit_id IN ({_UNITS})"
_DELETES = [
    f"DELETE FROM complaint_events WHERE complaint_id IN ({_TICKETS})",
    f"DELETE FROM ai_runs WHERE complaint_id IN ({_TICKETS})",
    f"DELETE FROM jobs WHERE complaint_id IN ({_TICKETS})",
    f"DELETE FROM maintenance_visits WHERE complaint_id IN ({_TICKETS}) "
    "OR asset_id IN (SELECT id FROM assets WHERE property_id = :p)",
    f"UPDATE complaints SET same_as = NULL WHERE id IN ({_TICKETS})",
    "DELETE FROM complaints WHERE property_id = :p",
    "DELETE FROM assets WHERE property_id = :p",
    f"DELETE FROM renovation_applications WHERE unit_id IN ({_UNITS})",
    "DELETE FROM bookings WHERE facility_id IN (SELECT id FROM facilities WHERE property_id = :p)",
    "DELETE FROM facility_closures WHERE facility_id IN (SELECT id FROM facilities WHERE property_id = :p)",
    "DELETE FROM facilities WHERE property_id = :p",
    f"DELETE FROM fee_reminders WHERE invoice_id IN (SELECT id FROM fee_invoices WHERE unit_id IN ({_UNITS}))",
    f"DELETE FROM fee_payments WHERE invoice_id IN (SELECT id FROM fee_invoices WHERE unit_id IN ({_UNITS}))",
    f"DELETE FROM fee_invoices WHERE unit_id IN ({_UNITS})",
    f"DELETE FROM water_reading_changes WHERE reading_id IN (SELECT id FROM water_readings WHERE unit_id IN ({_UNITS}))",
    f"DELETE FROM water_readings WHERE unit_id IN ({_UNITS})",
    f"DELETE FROM registration_codes WHERE unit_id IN ({_UNITS})",
    f"DELETE FROM resident_profiles WHERE unit_id IN ({_UNITS})",
    f"DELETE FROM residents WHERE id IN ({_RESIDENTS})",
    "DELETE FROM units WHERE property_id = :p",
    "DELETE FROM announcements WHERE property_id = :p",
    "DELETE FROM property_services WHERE property_id = :p",
    "DELETE FROM property_access WHERE property_id = :p",
    "DELETE FROM company_properties WHERE property_id = :p",
    "DELETE FROM fee_settings WHERE property_id = :p",
    "DELETE FROM properties WHERE id = :p",
]


_COUNTS = (f"SELECT (SELECT count(*) FROM ({_TICKETS}) t) AS tickets, (SELECT count(*) FROM ({_UNITS}) u) AS units, "
           f"(SELECT count(*) FROM ({_RESIDENTS}) r) AS residents")
_PHOTOS = (f"SELECT photo_path FROM complaints WHERE id IN ({_TICKETS}) AND photo_path IS NOT NULL "
           f"UNION SELECT photo_path FROM jobs WHERE complaint_id IN ({_TICKETS}) AND photo_path IS NOT NULL")
_CHECKPOINTS = {  # saved AI workflow state (LangGraph), when those tables exist
    "checkpoint_writes": "DELETE FROM checkpoint_writes WHERE thread_id = ANY(:t)",
    "checkpoint_blobs": "DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:t)",
    "checkpoints": "DELETE FROM checkpoints WHERE thread_id = ANY(:t)",
}


def delete_property(conn: Connection, property_id: int) -> dict[str, Any]:
    """Removes every record of the property (the caller checks it is archived, exported and confirmed).
    Returns counts and the photo files to delete AFTER the transaction is committed."""
    counts = conn.execute(text(_COUNTS), {"p": property_id}).one()
    photos = list(conn.execute(text(_PHOTOS), {"p": property_id}).scalars())
    threads = [f"complaint-{i}" for i in conn.execute(text(_TICKETS), {"p": property_id}).scalars()]
    for sql in _DELETES:
        conn.execute(text(sql), {"p": property_id})
    for table, sql in _CHECKPOINTS.items():
        if conn.execute(text("SELECT to_regclass(:t)"), {"t": table}).scalar():
            conn.execute(text(sql), {"t": threads})
    return {"tickets": counts.tickets, "units": counts.units, "residents": counts.residents, "photos": photos}


def remove_photos(names: list[str]) -> None:
    for name in names:
        delete_photo(name)
