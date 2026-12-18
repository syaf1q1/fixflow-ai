"""Mock residents for demos and testing (Day 11): fills every property's Residents page and links each one to a
pretend phone in Fake Telegram, so you can chat as any of them at http://localhost:8000/fake-telegram.

    python -m app.mock_residents            # add 8 per active property (run again: nothing is added twice)
    python -m app.mock_residents --remove   # take them out again (moved out if they already have tickets or bookings)

- Mock data only: made-up names, emails at residents.fixflow.test (never delivered), phones 012-1xx xxxx.
- No email is sent: the profile is saved as "email confirmed", then linked with the same code the bot uses when a
  resident presses "Share my phone number" (app.residents.link_telegram).
- Needs FAKE_TELEGRAM=on for the chats to work, and Redis running (the pretend phones' names live there).
"""

import sys

from sqlalchemy import text

from app import residents
from app.audit import audit
from app.bot import fake_telegram
from app.db import get_engine

DOMAIN = "residents.fixflow.test"
PER_PROPERTY = 8
NAMES = [
    "Nur Aisyah Rahman", "Lee Chong Ming", "Kavitha Subramaniam", "Muhammad Hafiz Ismail", "Wong Siew Lan",
    "Arjun Pillai", "Farah Nadia Zulkifli", "Chan Kok Wai", "Deepa Ramasamy", "Amirul Hakim Yusof",
    "Ong Li Ting", "Suresh Nair", "Nabilah Ahmad", "Teoh Jun Hao", "Lakshmi Krishnan", "Iskandar Shah",
    "Goh Pei Shan", "Vijay Raman", "Hidayah Mohd Noor", "Yap Kar Mun", "Sanjay Menon", "Aina Sofea Azman",
    "Lim Boon Keat", "Meena Selvam", "Zulhilmi Omar", "Ng Hui Min", "Ravi Chandran", "Syazana Kamal",
    "Khoo Wei Lun", "Anitha Gopal", "Hakimi Roslan", "Tan Mei Yee",
]
SHORT = {"RESIDENSI": "Residensi", "SERI-MURNI": "Seri Murni", "BUNGA-RAYA": "Bunga Raya"}

PROPERTIES = "SELECT id, code, name FROM properties WHERE archived_at IS NULL AND active ORDER BY id"
FREE_UNITS = (
    "SELECT u.id, u.unit_no FROM units u WHERE u.property_id = :p AND NOT EXISTS "
    "(SELECT 1 FROM resident_profiles rp WHERE rp.unit_id = u.id AND rp.moved_out_at IS NULL) "
    "ORDER BY md5(u.unit_no) LIMIT :n"
)
ALREADY = (
    "SELECT count(*) FROM resident_profiles rp JOIN units u ON u.id = rp.unit_id "
    "WHERE u.property_id = :p AND rp.email LIKE :d AND rp.moved_out_at IS NULL"
)
ADMIN = (
    "SELECT s.id FROM staff_users s JOIN property_access a ON a.staff_id = s.id WHERE a.property_id = :p "
    "AND s.role = 'admin' ORDER BY s.id LIMIT 1"
)
ANY_MANAGER = "SELECT id FROM staff_users WHERE role = 'manager' ORDER BY id LIMIT 1"
PHONE_TAKEN = "SELECT 1 FROM resident_profiles WHERE phone = :ph AND moved_out_at IS NULL"
INSERT = (
    "INSERT INTO resident_profiles (unit_id, full_name, email, phone, occupant, created_by, email_verified_at) "
    "VALUES (:u, :n, :e, :ph, :o, :by, now()) RETURNING id"
)
TELEGRAM_TAKEN = "SELECT 1 FROM residents WHERE telegram_user_id = :t"
MINE = (
    "SELECT rp.id, rp.resident_id, r.telegram_user_id, "
    "EXISTS (SELECT 1 FROM complaints c WHERE c.resident_id = rp.resident_id) "
    "OR EXISTS (SELECT 1 FROM bookings b WHERE b.resident_id = rp.resident_id) AS has_history "
    "FROM resident_profiles rp LEFT JOIN residents r ON r.id = rp.resident_id "
    "WHERE rp.email LIKE :d AND rp.moved_out_at IS NULL"
)
DELETE_PROFILE = "DELETE FROM resident_profiles WHERE id = :i"
DELETE_RESIDENT = "DELETE FROM residents WHERE id = :r"


def _free_account(conn, used: set[int]) -> int:
    """The next pretend phone number nobody uses (not in Fake Telegram's list, not linked in the database)."""
    for number in range(1, fake_telegram.MAX_ACCOUNTS + 1):
        if number in used:
            continue
        if conn.execute(text(TELEGRAM_TAKEN), {"t": fake_telegram.account_id(number)}).scalar():
            continue
        used.add(number)
        return number
    raise RuntimeError("All 999 pretend phones are in use.")


def add() -> None:
    used = set(fake_telegram.names())
    made = 0
    with get_engine().begin() as conn:
        by = conn.execute(text(ANY_MANAGER)).scalar()
        names = iter(NAMES * 4)
        serial = 0
        for prop in conn.execute(text(PROPERTIES)).mappings().all():
            have = conn.execute(text(ALREADY), {"p": prop["id"], "d": f"%@{DOMAIN}"}).scalar_one()
            need = PER_PROPERTY - have
            if need <= 0:
                print(f"{prop['name']}: already has {have} mock residents")
                continue
            creator = conn.execute(text(ADMIN), {"p": prop["id"]}).scalar() or by
            units = conn.execute(text(FREE_UNITS), {"p": prop["id"], "n": need}).mappings().all()
            for unit in units:
                name = next(names)
                serial += 1
                phone = None
                while phone is None or conn.execute(text(PHONE_TAKEN), {"ph": phone}).scalar():
                    phone = residents.normalise_phone(f"012-1{prop['id'] % 100:02d} {serial:04d}")
                    serial += 1
                email = f"{name.lower().replace(' ', '.')}@{DOMAIN}"
                conn.execute(text(INSERT), {"u": unit["id"], "n": name, "e": email, "ph": phone,
                                            "o": "tenant" if serial % 3 == 0 else "owner", "by": creator})
                number = _free_account(conn, used)
                chat = fake_telegram.account_id(number)
                outcome, found = residents.link_telegram(conn, chat, chat, phone)
                if outcome != "linked":
                    raise RuntimeError(f"Could not link {name}: {outcome}")
                fake_telegram.set_name(number, f"{name.split()[0]} ({SHORT.get(prop['code'], prop['name'])})")
                fake_telegram.bot_said(chat, f"✅ Linked (mock resident): {name}, unit {unit['unit_no']}, {prop['name']}.")
                made += 1
            print(f"{prop['name']}: added {len(units)}")
        audit(conn, "manager", by, "seed_mock_residents", f"count:{made}")
    print(f"Done: {made} mock residents, each linked to a pretend phone in Fake Telegram.")


def remove() -> None:
    gone = moved = 0
    numbers = {fake_telegram.account_id(n): n for n in fake_telegram.names()}
    with get_engine().begin() as conn:
        for row in conn.execute(text(MINE), {"d": f"%@{DOMAIN}"}).mappings().all():
            if row["telegram_user_id"] in numbers:
                fake_telegram.forget(numbers[row["telegram_user_id"]])
            if row["has_history"]:
                residents.move_out(conn, row["id"])  # keep their tickets and bookings with the unit
                moved += 1
            else:
                conn.execute(text(DELETE_PROFILE), {"i": row["id"]})
                if row["resident_id"] is not None:
                    conn.execute(text(DELETE_RESIDENT), {"r": row["resident_id"]})
                gone += 1
    print(f"Removed {gone} mock residents; {moved} with tickets or bookings were moved out instead.")


if __name__ == "__main__":
    remove() if "--remove" in sys.argv else add()
