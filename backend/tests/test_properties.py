"""Improvement guide item 3 (FR-44): several properties with separate data.

Guide test: create the same unit number (A-01-03) in two demo properties. A manager with access to both can switch
between them. Staff given only Residensi cannot open the other property's records, even with a direct link (or a
changed cookie). Also: removing a staff member's property access works at once (guide item 4's last sentence), a
resident's one-time code decides which A-01-03 they are, and same-problem joining never crosses properties.
Uses the Docker database (skipped if down). The test property and everything in it are removed afterwards.
"""


import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.ai.same_problem import find_candidates
from app.bot.handlers import reply_for
from app.db import get_engine
from app.main import app
from app.security.codes import hash_code
from app.security.passwords import hash_password

CODE = "TEST-ECO"
DOMAIN = "@test-properties.fixflow.test"
PASSWORD = "Test-Password-2026"
ECO_RESIDENT, RES_RESIDENT = 900000171, 900000172  # fake Telegram user ids


def clean(conn):
    eco = "SELECT id FROM properties WHERE code = :c"
    mine = ("SELECT c.id FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
            f"WHERE c.property_id IN ({eco}) OR r.telegram_user_id IN (:a, :b)")
    params = {"c": CODE, "a": ECO_RESIDENT, "b": RES_RESIDENT}
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), params)
    conn.execute(text(f"DELETE FROM fee_invoices WHERE unit_id IN (SELECT id FROM units WHERE property_id IN ({eco}))"),
                 params)
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), params)
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id IN (:a, :b)"), params)
    conn.execute(text(f"DELETE FROM registration_codes WHERE unit_id IN (SELECT id FROM units WHERE property_id IN ({eco})) "
                     ), params)
    conn.execute(text(f"DELETE FROM property_access WHERE property_id IN ({eco})"), params)
    conn.execute(text(f"DELETE FROM fee_settings WHERE property_id IN ({eco})"), params)
    conn.execute(text(f"DELETE FROM units WHERE property_id IN ({eco})"), params)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM properties WHERE code = :c"), params)


@pytest.fixture
def world():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            ids = {}
            for role in ("staff", "admin"):  # FR-45: "admin" here is the management company (role manager)
                ids[role] = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                                              "VALUES (:e, :p, :r, true) RETURNING id"),
                                         {"e": role + DOMAIN, "p": hash_password(PASSWORD),
                                          "r": "manager" if role == "admin" else role}).scalar_one()
            conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:s, 1)"), {"s": ids["staff"]})
    except OperationalError:
        pytest.skip("Database not running")
    clients = {}
    for role in ("staff", "admin"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
        clients[role] = client
    admin = clients["admin"]
    eco = admin.post("/properties", json={"code": CODE, "name": "Eco Residence (test)", "kind": "serviced_apartment", "state": "Selangor"})
    assert eco.status_code == 200
    eco_id = eco.json()["id"]
    made = admin.post(f"/properties/{eco_id}/units", json={"blocks": ["A"], "floors": 1, "units_per_floor": 3}).json()
    assert made["units_made"] == 3 and made["units"] == 3
    # The same unit number in both properties, each with a resident and a ticket.
    with get_engine().begin() as conn:
        for telegram_id, prop in ((ECO_RESIDENT, eco_id), (RES_RESIDENT, 1)):
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) SELECT id, :t, :t "
                              "FROM units WHERE unit_no = 'A-01-03' AND property_id = :p"), {"t": telegram_id, "p": prop})
        tickets = {}
        for telegram_id, name in ((ECO_RESIDENT, "eco"), (RES_RESIDENT, "res")):
            tickets[name] = conn.execute(text(
                "INSERT INTO complaints (resident_id, text, status, route, complaint_type, location, job_note) "
                "SELECT id, 'Properties test lampu koridor', 'open', 'staff', 'electrical', 'common_area', "
                "'Corridor light, level 1' FROM residents WHERE telegram_user_id = :t RETURNING id"),
                {"t": telegram_id}).scalar_one()  # no property given: the trigger takes it from the unit
    yield {**clients, "eco": eco_id, "ids": ids, "tickets": tickets}
    with get_engine().begin() as conn:
        clean(conn)


def visible(client, ticket):
    return [r["id"] for r in client.get("/complaints", params={"q": f"FF-{ticket:06d}"}).json()]


def test_guide_same_unit_in_two_properties(world):
    admin, staff, eco, tickets = world["admin"], world["staff"], world["eco"], world["tickets"]
    with get_engine().connect() as conn:  # the trigger put each ticket in its unit's property
        props = dict(conn.execute(text("SELECT id, property_id FROM complaints WHERE id = ANY(:t)"),
                                  {"t": list(tickets.values())}).all())
    assert props == {tickets["eco"]: eco, tickets["res"]: 1}
    # The manager sees both properties and switches between them.
    mine = admin.get("/properties/mine").json()
    assert {p["id"] for p in mine["properties"]} >= {1, eco}
    assert admin.post("/properties/select", json={"property_id": eco}).json()["name"] == "Eco Residence (test)"
    assert visible(admin, tickets["eco"]) == [tickets["eco"]] and visible(admin, tickets["res"]) == []
    eco_history = admin.get("/units/A-01-03/history").json()
    assert [t["id"] for t in eco_history["tickets"]] == [tickets["eco"]]
    admin.post("/properties/select", json={"property_id": 1})
    assert visible(admin, tickets["res"]) == [tickets["res"]] and visible(admin, tickets["eco"]) == []
    # Staff with only Residensi: never the other property, even by direct link or a changed cookie.
    assert [p["id"] for p in staff.get("/properties/mine").json()["properties"]] == [1]
    assert staff.post("/properties/select", json={"property_id": eco}).status_code == 404
    assert staff.get(f"/complaints/{tickets['eco']}").status_code == 404
    assert staff.post(f"/complaints/{tickets['eco']}/escalate", json={"reason": "Looking around"}).status_code == 404
    assert staff.post(f"/complaints/{tickets['eco']}/close").status_code == 404
    staff.cookies.set("ff_property", str(eco))
    assert visible(staff, tickets["eco"]) == [] and visible(staff, tickets["res"]) == [tickets["res"]]
    assert [t["id"] for t in staff.get("/units/A-01-03/history").json()["tickets"]] == [tickets["res"]]
    assert staff.get(f"/complaints/{tickets['res']}").status_code == 200


def test_access_can_be_given_and_removed(world):
    admin, staff, eco, ids = world["admin"], world["staff"], world["eco"], world["ids"]
    assert admin.post(f"/properties/{eco}/staff", json={"staff_id": ids["staff"], "allowed": True}).status_code == 200
    assert staff.get(f"/complaints/{world['tickets']['eco']}").status_code == 200
    assert any(s["allowed"] for s in admin.get(f"/properties/{eco}/staff").json() if s["id"] == ids["staff"])
    admin.post(f"/properties/{eco}/staff", json={"staff_id": ids["staff"], "allowed": False})
    assert staff.get(f"/complaints/{world['tickets']['eco']}").status_code == 404  # at once
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE action IN ('grant_property', 'remove_property') "
                                 "AND target = :t"), {"t": f"staff:{ids['staff']}:property:{eco}"}).scalar() == 2
    assert staff.get("/properties").status_code == 403 and staff.post("/properties", json={
        "code": "NOPE", "name": "Nope"}).status_code == 403


def test_registration_code_decides_which_unit(world):
    eco = world["eco"]
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": ECO_RESIDENT + 100})
        hashes = []
        for prop, code in ((1, "RTWQ-7892"), (eco, "KXMP-3456")):
            hashes.append(hash_code(code))
            conn.execute(text("INSERT INTO registration_codes (unit_id, code_hash, expires_at) SELECT id, :h, "
                              "now() + interval '1 day' FROM units WHERE unit_no = 'A-01-02' AND property_id = :p"),
                         {"h": hashes[-1], "p": prop})
        reply_for(conn, ECO_RESIDENT + 100, ECO_RESIDENT + 100, "A-01-02 KXMP-3456")
        prop = conn.execute(text("SELECT u.property_id FROM residents r JOIN units u ON u.id = r.unit_id "
                                 "WHERE r.telegram_user_id = :t"), {"t": ECO_RESIDENT + 100}).scalar()
        conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": ECO_RESIDENT + 100})
        conn.execute(text("DELETE FROM registration_codes WHERE code_hash = ANY(:h)"), {"h": hashes})
    assert prop == eco


def test_same_problem_never_joins_across_properties_and_archive(world):
    admin, eco, tickets = world["admin"], world["eco"], world["tickets"]
    with get_engine().connect() as conn:
        found = find_candidates(conn, tickets["eco"], "electrical")
    assert tickets["res"] not in [c.id for c in found]
    # Fees: issuing in the test property makes invoices for its 3 units only.
    admin.post("/properties/select", json={"property_id": eco})
    assert admin.post("/fees/issue", json={"period": "2032-01"}).json()["invoices_made"] == 3
    # Archived: kept, but nobody can switch to it.
    assert admin.post(f"/properties/{eco}/archive").json()["archived"] is True
    assert eco not in [p["id"] for p in admin.get("/properties/mine").json()["properties"]]
    assert admin.post("/properties/select", json={"property_id": eco}).status_code == 404
    assert next(r for r in admin.get("/properties").json() if r["id"] == eco)["archived_at"] is not None
    assert admin.post("/properties", json={"code": "bad code!", "name": "Bad"}).status_code == 422


def test_invite_chooses_the_property_not_the_one_selected_now(world, monkeypatch):
    """A manager working in Residensi invites a JMB admin for another property: the new admin gets only that one,
    and the Accounts list shows it (bug found 17 Dec 2026: new admins all landed in Residensi)."""
    monkeypatch.setattr("app.routers.users.send_verification_email", lambda to, link: None)
    manager = world["admin"]
    made = manager.post("/users", json={"email": "eco-admin" + DOMAIN, "role": "admin", "property_id": world["eco"]})
    assert made.status_code == 201
    with get_engine().connect() as conn:
        props = conn.execute(text("SELECT property_id FROM property_access WHERE staff_id = :s"),
                             {"s": made.json()["id"]}).scalars().all()
    assert props == [world["eco"]]
    row = next(u for u in manager.get("/users").json() if u["email"] == "eco-admin" + DOMAIN)
    assert row["properties"] == "Eco Residence (test)"
    bad = manager.post("/users", json={"email": "nowhere" + DOMAIN, "role": "staff", "property_id": 987654})
    assert bad.status_code == 404  # a property that does not exist (or the inviter may not open)
