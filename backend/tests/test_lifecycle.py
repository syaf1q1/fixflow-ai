"""FR-46: the management company's full control, and one system for four property types.

- A property that leaves our management: hold (archive) → export (ZIP of CSV files) → delete permanently, only in that
  order and only with its code typed. Every record of it goes; other properties are untouched; the audit log keeps it.
- Services per property type (defaults, switch on/off; water billing follows its service) and the standard facilities.
- Accounts: switched off (no login, session ends), back on (new link), removed (deleted, or email wiped when history
  names it). A JMB admin cannot touch admin/manager accounts or their own.
- Contractor companies: removed when unused; contract ended and logins stopped when they have past jobs; refused while
  they have open jobs.
Uses the Docker database (skipped if down). Everything made here is removed afterwards; no email is sent.
"""

import io
import zipfile
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.routers import users
from app.security.passwords import hash_password

DOMAIN = "@test-lifecycle.fixflow.test"
PASSWORD = "Test-Password-2026"
CODE = "LIFE-TEST"
RESIDENT = 900000191
COMPANIES = ("Lifecycle Test Unused Sdn Bhd", "Lifecycle Test Used Sdn Bhd")


def clean(conn):
    pid = conn.execute(text("SELECT id FROM properties WHERE code = :c"), {"c": CODE}).scalar()
    if pid:
        from app.property_lifecycle import delete_property
        delete_property(conn, pid)
    mine = "SELECT id FROM complaints WHERE text LIKE 'Lifecycle test%'"
    conn.execute(text(f"DELETE FROM jobs WHERE complaint_id IN ({mine})"))
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"))
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    ids = "SELECT id FROM staff_users WHERE email LIKE :d OR email LIKE 'removed-%@removed.invalid'"
    conn.execute(text(f"DELETE FROM email_verifications WHERE user_id IN ({ids})"), {"d": "%" + DOMAIN})
    conn.execute(text(f"DELETE FROM property_access WHERE staff_id IN ({ids})"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d OR email LIKE 'removed-%@removed.invalid'"),
                 {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = ANY(:n)"), {"n": list(COMPANIES)})


def account(conn, name, role, company=None):
    uid = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, company_id, email_verified) "
                            "VALUES (:e, :p, :r, :c, true) RETURNING id"),
                       {"e": name + DOMAIN, "p": hash_password(PASSWORD), "r": role, "c": company}).scalar_one()
    if role in ("staff", "admin"):
        conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:u, 1)"), {"u": uid})
    return uid


def login(name):
    client = TestClient(app)
    response = client.post("/auth/login", json={"email": name + DOMAIN, "password": PASSWORD})
    return client, response.status_code


@pytest.fixture
def world(monkeypatch):
    links = []
    monkeypatch.setattr(users, "_send_link", lambda conn, user_id, email: links.append(user_id))
    try:
        with get_engine().begin() as conn:
            clean(conn)
            ids = {name: account(conn, name, role) for name, role in
                   (("manager", "manager"), ("jmb", "admin"), ("other-jmb", "admin"), ("staff", "staff"),
                    ("busy-staff", "staff"))}
    except OperationalError:
        pytest.skip("Database not running")
    clients = {name: login(name)[0] for name in ("manager", "jmb")}
    yield {**clients, "ids": ids, "links": links}
    with get_engine().begin() as conn:
        clean(conn)


def test_property_hold_export_delete(world):
    manager, jmb = world["manager"], world["jmb"]
    made = manager.post("/properties", json={"code": CODE, "name": "Lifecycle Test Apartments", "kind": "apartment", "state": "Selangor"})
    assert made.status_code == 200, made.text
    pid = made.json()["id"]
    assert manager.post(f"/properties/{pid}/units", json={"blocks": ["A"], "floors": 2, "units_per_floor": 2}).json()[
        "units_made"] == 4
    assert manager.post(f"/properties/{pid}/facilities/template").json()["added"] >= 13
    with get_engine().begin() as conn:  # a resident, a ticket with its timeline and a fee bill in that property
        unit = conn.execute(text("SELECT id FROM units WHERE property_id = :p AND unit_no = 'A-01-01'"),
                            {"p": pid}).scalar_one()
        resident = conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                                     "VALUES (:u, :t, :t) RETURNING id"), {"u": unit, "t": RESIDENT}).scalar_one()
        ticket = conn.execute(text("INSERT INTO complaints (resident_id, text, status, route) VALUES "
                                   "(:r, 'Lifecycle test: paip bocor', 'open', 'staff') RETURNING id"),
                              {"r": resident}).scalar_one()
        conn.execute(text("INSERT INTO complaint_events (complaint_id, actor_type, event) VALUES (:c, 'system', 'created')"),
                     {"c": ticket})
        conn.execute(text("INSERT INTO fee_invoices (unit_id, period, amount_rm) VALUES (:u, '2026-12-01', 95)"),
                     {"u": unit})
        other_units = conn.execute(text("SELECT count(*) FROM units WHERE property_id = 1")).scalar()

    assert jmb.get(f"/properties/{pid}/export").status_code == 403  # only the management company
    assert manager.post(f"/properties/{pid}/delete", json={"confirm_code": CODE}).status_code == 409  # not on hold
    assert manager.post(f"/properties/{pid}/archive").status_code == 200
    assert manager.post(f"/properties/{pid}/delete", json={"confirm_code": CODE}).status_code == 409  # no export yet

    export = manager.get(f"/properties/{pid}/export")
    assert export.status_code == 200 and export.headers["content-type"] == "application/zip"
    files = zipfile.ZipFile(io.BytesIO(export.content))
    assert {"property.csv", "units.csv", "tickets.csv", "fee_invoices.csv", "residents.csv"} <= set(files.namelist())
    assert "Lifecycle test: paip bocor" in files.read("tickets.csv").decode("utf-8-sig")
    assert str(RESIDENT) not in "".join(files.read(n).decode("utf-8-sig") for n in files.namelist())  # no Telegram ids

    assert manager.post(f"/properties/{pid}/delete", json={"confirm_code": "WRONG"}).status_code == 422
    done = manager.post(f"/properties/{pid}/delete", json={"confirm_code": CODE.lower()})
    assert done.status_code == 200, done.text
    assert done.json()["tickets"] == 1 and done.json()["units"] == 4 and done.json()["residents"] == 1
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM properties WHERE id = :p"), {"p": pid}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM complaints WHERE id = :c"), {"c": ticket}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM units WHERE property_id = 1")).scalar() == other_units
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE action = 'delete_property' "
                                 "AND target LIKE :t"), {"t": f"property:{pid}:%"}).scalar() == 1


def test_resume_brings_an_archived_property_back(world):
    manager = world["manager"]
    pid = manager.post("/properties", json={"code": CODE, "name": "Lifecycle Test Terrace", "kind": "terrace", "state": "Johor"}).json()["id"]
    assert manager.post(f"/properties/{pid}/archive").status_code == 200
    resumed = manager.post(f"/properties/{pid}/resume")
    assert resumed.status_code == 200 and resumed.json()["archived_at"] is None
    assert manager.post(f"/properties/{pid}/resume").status_code == 404  # not archived any more


def test_services_follow_the_property_type(world):
    manager, jmb = world["manager"], world["jmb"]
    condo = jmb.get("/properties/1/services").json()
    assert condo["lift"] and condo["water_billing"] and not condo["back_lane"]
    terrace = manager.get("/properties").json()
    bunga = next(p["id"] for p in terrace if p["code"] == "BUNGA-RAYA")
    landed = manager.get(f"/properties/{bunga}/services").json()
    assert landed["back_lane"] and landed["playground"] and not landed["lift"] and not landed["water_billing"]
    assert jmb.get(f"/properties/{bunga}/services").status_code == 404  # not their property
    assert jmb.post("/properties/1/services", json={"pool": False}).status_code == 403
    assert manager.post("/properties/1/services", json={"teleport": True}).status_code == 422
    try:
        changed = manager.post("/properties/1/services", json={"water_billing": False, "pool": False}).json()
        assert not changed["water_billing"] and not changed["pool"] and changed["lift"]
        with get_engine().connect() as conn:
            assert conn.execute(text("SELECT water_managed FROM fee_settings WHERE property_id = 1")).scalar() is False
    finally:
        with get_engine().begin() as conn:
            conn.execute(text("DELETE FROM property_services WHERE property_id = 1"))
            conn.execute(text("UPDATE fee_settings SET water_managed = true WHERE property_id = 1"))


def test_switch_off_back_on_and_remove_accounts(world):
    jmb, ids = world["jmb"], world["ids"]
    staff_client, status = login("staff")
    assert status == 200
    assert jmb.post(f"/users/{ids['jmb']}/deactivate").status_code == 409            # not yourself
    assert jmb.post(f"/users/{ids['other-jmb']}/deactivate").status_code == 403      # admins: management company only
    assert jmb.post(f"/users/{ids['manager']}/remove").status_code == 403

    assert jmb.post(f"/users/{ids['staff']}/deactivate").status_code == 204
    assert staff_client.get("/auth/me").status_code == 401                            # the open session stops at once
    assert login("staff")[1] == 401                                                   # and no new login
    listed = {u["id"]: u for u in jmb.get("/users").json()}
    assert listed[ids["staff"]]["active"] is False

    assert jmb.post(f"/users/{ids['staff']}/reactivate").status_code == 204
    assert world["links"] == [ids["staff"]]                                           # a new link to choose a password
    assert jmb.post(f"/users/{ids['staff']}/reactivate").status_code == 409

    removed = jmb.post(f"/users/{ids['staff']}/remove").json()
    assert removed == {"id": ids["staff"], "removed": True, "history_kept": False}
    with get_engine().begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM staff_users WHERE id = :u"), {"u": ids["staff"]}).scalar() == 0
        conn.execute(text("INSERT INTO complaints (source, text, status, route, logged_by, unit_id) SELECT 'walk_in', "
                          "'Lifecycle test: logged at the counter', 'open', 'staff', :u, id FROM units "
                          "WHERE property_id = 1 LIMIT 1"), {"u": ids["busy-staff"]})
    kept = jmb.post(f"/users/{ids['busy-staff']}/remove").json()
    assert kept["history_kept"] is True
    with get_engine().connect() as conn:
        row = conn.execute(text("SELECT email, deactivated_at FROM staff_users WHERE id = :u"),
                           {"u": ids["busy-staff"]}).one()
        assert row.email == f"removed-{ids['busy-staff']}@removed.invalid" and row.deactivated_at is not None
        assert conn.execute(text("SELECT count(*) FROM property_access WHERE staff_id = :u"),
                            {"u": ids["busy-staff"]}).scalar() == 0
    assert world["manager"].post(f"/users/{ids['other-jmb']}/deactivate").status_code == 204  # the manager may


def test_remove_contractor_companies(world):
    manager, jmb = world["manager"], world["jmb"]
    with get_engine().begin() as conn:
        unused, used = (conn.execute(text("INSERT INTO contractor_companies (name, trade, active) VALUES (:n, 'general', true) "
                                          "RETURNING id"), {"n": n}).scalar_one() for n in COMPANIES)
        account(conn, "unused-login", "contractor", unused)
        account(conn, "used-login", "contractor", used)
        ticket = conn.execute(text("INSERT INTO complaints (source, text, status, route, unit_id) SELECT 'schedule', 'Lifecycle test: job', "
                                   "'open', 'staff', id FROM units WHERE property_id = 1 LIMIT 1 RETURNING id")).scalar_one()
        job = conn.execute(text("INSERT INTO jobs (complaint_id, company_id, assigned_by, status) VALUES (:c, :co, :u, "
                                "'in_progress') RETURNING id"),
                           {"c": ticket, "co": used, "u": world["ids"]["manager"]}).scalar_one()
    assert jmb.post(f"/contractors/{unused}/remove").status_code == 403               # management company only
    assert manager.post(f"/contractors/{used}/remove").status_code == 409             # open job
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE jobs SET status = 'verified' WHERE id = :j"), {"j": job})
    ended = manager.post(f"/contractors/{used}/remove").json()
    assert ended["deleted"] is False and ended["contract_ended"] is True and ended["logins_stopped"] == 1
    assert login("used-login")[1] == 401
    with get_engine().connect() as conn:
        row = conn.execute(text("SELECT active, contract_end FROM contractor_companies WHERE id = :c"), {"c": used}).one()
        assert row.active is False and row.contract_end <= date.today()
    gone = manager.post(f"/contractors/{unused}/remove").json()
    assert gone["deleted"] is True
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM contractor_companies WHERE id = :c"), {"c": unused}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM staff_users WHERE email = :e"),
                            {"e": "unused-login" + DOMAIN}).scalar() == 0
