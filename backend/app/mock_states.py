"""Mock properties in five more states (Day 11) so the HQ map shows Malaysia-wide coverage:
Perak, Melaka, Johor, Pahang and Pulau Pinang (Penang), each with units, facilities, fee settings, a JMB admin, a staff member,
a local contractor company with one contractor login, and 8 mock residents (via app.mock_residents).

    python -m app.mock_states            # add them (run again: nothing is added twice)
    python -m app.mock_states --remove   # take them out again (only while they have no tickets, bookings or bills)

- Mock data only: made-up places and names; logins use emails at demo.fixflow.test (never delivered).
- Each login gets its own random password, written only to data/demo_logins.local.csv (git ignores *.local.csv).
  Nothing is printed: open that file to log in. No email or Telegram message is sent.
"""

import csv
import secrets
import sys
from pathlib import Path

from sqlalchemy import text

from app import catalogue, mock_residents
from app.audit import audit
from app.bot import fake_telegram
from app.db import get_engine
from app.security.passwords import hash_password

DOMAIN = "demo.fixflow.test"
LOGINS = Path(__file__).resolve().parents[2] / "data" / "demo_logins.local.csv"

# code, name, kind, address, state, city, postcode, lat, lng, blocks or streets, floors or rows, units per floor or row, fee
PROPERTIES = [
    ("KINTA-HTS", "Kinta Heights", "condominium", "Jalan Kinta Heights, Ipoh (mock)", "Perak", "Ipoh", "30450",
     4.597500, 101.090100, ("K1", "K2"), 10, 4, 180),
    ("BUKIT-BERUANG", "Taman Bukit Beruang", "terrace", "Jalan Bukit Beruang, Melaka (mock)", "Melaka", "Melaka",
     "75450", 2.248600, 102.281200, ("A", "B"), 2, 10, 85),
    ("DANGA-RES", "Residensi Danga", "condominium", "Jalan Danga Bay, Johor Bahru (mock)", "Johor", "Johor Bahru",
     "80200", 1.477900, 103.711500, ("D1", "D2"), 12, 4, 260),
    ("TELUK-CEMPEDAK", "Taman Teluk Cempedak", "semi_d", "Jalan Teluk Cempedak, Kuantan (mock)", "Pahang", "Kuantan",
     "25050", 3.811200, 103.372800, ("A", "B"), 2, 8, 110),
    ("GURNEY-RES", "Residensi Gurney", "condominium", "Persiaran Gurney, George Town (mock)", "Pulau Pinang", "George Town",
     "10250", 5.437400, 100.309800, ("G1", "G2"), 12, 4, 300),
]
# One local contractor company per state (general trade): code -> company name
LOCAL_COMPANY = {
    "KINTA-HTS": "Contoh Ipoh Maju Services",
    "BUKIT-BERUANG": "Contoh Melaka Baiki Enterprise",
    "DANGA-RES": "Contoh Johor Servis Sdn Bhd",
    "TELUK-CEMPEDAK": "Contoh Kuantan Pantai Services",
    "GURNEY-RES": "Contoh Pulau Pinang Maintenance",
}
SHORT = {"KINTA-HTS": "Kinta", "BUKIT-BERUANG": "Bukit Beruang", "DANGA-RES": "Danga",
         "TELUK-CEMPEDAK": "Teluk Cempedak", "GURNEY-RES": "Gurney"}

FIND = "SELECT id FROM properties WHERE code = :c"
INSERT_PROPERTY = (
    "INSERT INTO properties (code, name, kind, address, state, city, postcode, latitude, longitude, "
    "office_phone, guardhouse_phone, office_hours) VALUES (:c, :n, :k, :a, :s, :city, :pc, :lat, :lng, "
    "'03-0000 0001', '03-0000 0000', 'Mon-Fri 9 am - 5 pm, Sat 9 am - 1 pm') RETURNING id"
)
INSERT_UNIT = "INSERT INTO units (property_id, unit_no, block) VALUES (:p, :u, :b) ON CONFLICT (property_id, unit_no) DO NOTHING"
INSERT_FEES = (
    "INSERT INTO fee_settings (property_id, monthly_fee_rm, water_managed) VALUES (:p, :f, :w) "
    "ON CONFLICT (property_id) DO NOTHING"
)
FIND_COMPANY = "SELECT id FROM contractor_companies WHERE name = :n"
INSERT_COMPANY = (
    "INSERT INTO contractor_companies (name, trade, active, contract_start, contract_end, contract_note) "
    "VALUES (:n, 'general', true, current_date, current_date + 365, 'Mock local contractor') RETURNING id"
)
LINK_COMPANY = "INSERT INTO company_properties (company_id, property_id) VALUES (:c, :p) ON CONFLICT DO NOTHING"
# The panel companies serve every property too (no lift company for landed estates).
LINK_PANEL = (
    "INSERT INTO company_properties (company_id, property_id) SELECT id, :p FROM contractor_companies "
    "WHERE name = ANY(:panel) AND (:lifts OR trade <> 'lift') ON CONFLICT DO NOTHING"
)
PANEL = "SELECT name FROM contractor_companies WHERE id IN (SELECT company_id FROM company_properties WHERE property_id = 1)"
FIND_LOGIN = "SELECT id FROM staff_users WHERE email = :e"
INSERT_LOGIN = (
    "INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
    "VALUES (:e, :h, :r, true, :c) RETURNING id"
)
GRANT = "INSERT INTO property_access (staff_id, property_id, granted_by) VALUES (:s, :p, :by) ON CONFLICT DO NOTHING"
ANY_MANAGER = "SELECT id FROM staff_users WHERE role = 'manager' ORDER BY id LIMIT 1"
# Anything people did there (tickets, bookings, bills, notices...) keeps the property: archive it instead.
HISTORY = (
    "SELECT EXISTS (SELECT 1 FROM complaints WHERE property_id = :p) "
    "OR EXISTS (SELECT 1 FROM bookings b JOIN facilities f ON f.id = b.facility_id WHERE f.property_id = :p) "
    "OR EXISTS (SELECT 1 FROM announcements WHERE property_id = :p) "
    "OR EXISTS (SELECT 1 FROM property_holidays WHERE property_id = :p) "
    "OR EXISTS (SELECT 1 FROM assets WHERE property_id = :p) "
    "OR EXISTS (SELECT 1 FROM units u WHERE u.property_id = :p AND (EXISTS (SELECT 1 FROM fee_invoices x WHERE x.unit_id = u.id) "
    "OR EXISTS (SELECT 1 FROM water_readings x WHERE x.unit_id = u.id) "
    "OR EXISTS (SELECT 1 FROM renovation_applications x WHERE x.unit_id = u.id)))"
)
STAFF_OF = "SELECT id FROM staff_users WHERE email LIKE :e"
PROFILES_OF = (
    "SELECT rp.id, rp.resident_id, r.telegram_user_id FROM resident_profiles rp JOIN units u ON u.id = rp.unit_id "
    "LEFT JOIN residents r ON r.id = rp.resident_id WHERE u.property_id = :p"
)
# Removal order: whatever points at the property or its units first, the property last.
CLEAR = [
    "DELETE FROM property_access WHERE property_id = :p OR staff_id = ANY(:i)",
    "DELETE FROM notification_reads WHERE staff_id = ANY(:i)",
    "DELETE FROM notifications WHERE property_id = :p",
    "DELETE FROM staff_users WHERE id = ANY(:i)",
    "DELETE FROM company_properties WHERE property_id = :p",
    "DELETE FROM resident_profiles WHERE unit_id IN (SELECT id FROM units WHERE property_id = :p)",
    "DELETE FROM residents WHERE unit_id IN (SELECT id FROM units WHERE property_id = :p) OR id = ANY(:r)",
    "DELETE FROM registration_codes WHERE unit_id IN (SELECT id FROM units WHERE property_id = :p)",
    "DELETE FROM property_services WHERE property_id = :p",
    "DELETE FROM facilities WHERE property_id = :p",
    "DELETE FROM fee_settings WHERE property_id = :p",
    "DELETE FROM units WHERE property_id = :p",
    "DELETE FROM properties WHERE id = :p",
]
DROP_COMPANY = (
    "DELETE FROM contractor_companies WHERE name = :n AND NOT EXISTS "
    "(SELECT 1 FROM company_properties cp WHERE cp.company_id = contractor_companies.id) "
    "AND NOT EXISTS (SELECT 1 FROM staff_users s WHERE s.company_id = contractor_companies.id)"
)


def _units(groups: tuple[str, ...], rows: int, per_row: int) -> list[tuple[str, str]]:
    """Condos: block-floor-unit (K1-12-03). Landed: street-row-house (A-01-07), the same as the other estates.
    Condo blocks get their own names (K1, D1, G1...) so no flat number repeats Residensi's (A-10-01), which the
    tests and the bot look up by number."""
    return [(f"{g}-{r:02d}-{u:02d}", g) for g in groups for r in range(1, rows + 1) for u in range(1, per_row + 1)]


def _login(conn, email: str, role: str, company: int | None, saved: list[dict], where: str) -> int:
    found = conn.execute(text(FIND_LOGIN), {"e": email}).scalar()
    if found:
        return found
    password = "Demo-" + secrets.token_urlsafe(9)
    saved.append({"property": where, "role": role, "email": email, "password": password})
    return conn.execute(text(INSERT_LOGIN), {"e": email, "h": hash_password(password), "r": role, "c": company}).scalar_one()


def add() -> None:
    saved: list[dict] = []
    with get_engine().begin() as conn:
        by = conn.execute(text(ANY_MANAGER)).scalar()
        panel = [r[0] for r in conn.execute(text(PANEL))]
        for code, name, kind, address, state, city, postcode, lat, lng, groups, rows, per_row, fee in PROPERTIES:
            pid = conn.execute(text(FIND), {"c": code}).scalar()
            if pid:
                print(f"{name}: already there")
            else:
                pid = conn.execute(text(INSERT_PROPERTY), {"c": code, "n": name, "k": kind, "a": address, "s": state,
                                                           "city": city, "pc": postcode, "lat": lat, "lng": lng}).scalar_one()
                for unit_no, group in _units(groups, rows, per_row):
                    conn.execute(text(INSERT_UNIT), {"p": pid, "u": unit_no, "b": group})
                conn.execute(text(INSERT_FEES), {"p": pid, "f": fee, "w": kind == "condominium"})
                catalogue.add_template_facilities(conn, pid)
                print(f"{name} ({city}, {state}): added")
            company = conn.execute(text(FIND_COMPANY), {"n": LOCAL_COMPANY[code]}).scalar() \
                or conn.execute(text(INSERT_COMPANY), {"n": LOCAL_COMPANY[code]}).scalar_one()
            conn.execute(text(LINK_COMPANY), {"c": company, "p": pid})
            conn.execute(text(LINK_PANEL), {"p": pid, "panel": panel, "lifts": kind == "condominium"})
            slug = code.lower()
            for role in ("admin", "staff"):
                staff = _login(conn, f"{role}.{slug}@{DOMAIN}", role, None, saved, name)
                conn.execute(text(GRANT), {"s": staff, "p": pid, "by": by})
            _login(conn, f"contractor.{slug}@{DOMAIN}", "contractor", company, saved, name)
        audit(conn, "manager", by, "seed_mock_states", f"logins:{len(saved)}")
    if saved:
        LOGINS.parent.mkdir(exist_ok=True)
        new = not LOGINS.exists()
        with LOGINS.open("a", newline="", encoding="utf-8") as f:
            out = csv.DictWriter(f, fieldnames=["property", "role", "email", "password"])
            if new:
                out.writeheader()
            out.writerows(saved)
        print(f"{len(saved)} new logins: passwords are in {LOGINS.relative_to(LOGINS.parents[1])} (not printed here).")
    mock_residents.SHORT.update(SHORT)
    mock_residents.add()  # 8 mock residents per property that has fewer, each with a pretend phone in Fake Telegram


def remove() -> None:
    phones = {fake_telegram.account_id(n): n for n in fake_telegram.names()}
    with get_engine().begin() as conn:
        for code, name, *_ in PROPERTIES:
            pid = conn.execute(text(FIND), {"c": code}).scalar()
            if not pid:
                continue
            if conn.execute(text(HISTORY), {"p": pid}).scalar():
                print(f"{name}: has tickets, bookings or bills, so it stays (archive it on the Properties page instead)")
                continue
            staff = [r[0] for r in conn.execute(text(STAFF_OF), {"e": f"%.{code.lower()}@{DOMAIN}"})]
            people = conn.execute(text(PROFILES_OF), {"p": pid}).mappings().all()
            for person in people:
                if person["telegram_user_id"] in phones:
                    fake_telegram.forget(phones[person["telegram_user_id"]])
            linked = [r["resident_id"] for r in people if r["resident_id"] is not None]
            for sql in CLEAR:
                conn.execute(text(sql), {"p": pid, "i": staff, "r": linked})
            conn.execute(text(DROP_COMPANY), {"n": LOCAL_COMPANY[code]})
            print(f"{name}: removed (property, units, logins, contractor and {len(people)} residents)")


if __name__ == "__main__":
    remove() if "--remove" in sys.argv else add()
