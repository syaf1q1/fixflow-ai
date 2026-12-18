"""Who may add whom (18 Dec 2026). The management company (manager) adds every kind of account but not residents.
A JMB admin adds staff for their own property, residents of their own property, and contractor logins for companies
that serve their own property - and sees and changes only those accounts. Uses the Docker database (skipped if down)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

DOMAIN = "@test-add-rules.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Test Add Rules Only-B Sdn Bhd"
PHONE = "+60129997788"


def clean(conn):
    mine = "SELECT id FROM staff_users WHERE email LIKE :d"
    d = {"d": "%" + DOMAIN}
    conn.execute(text("DELETE FROM resident_profiles WHERE email LIKE :d"), d)
    conn.execute(text(f"DELETE FROM audit_log WHERE actor_id IN ({mine}) AND actor_type IN ('manager', 'admin', 'staff')"), d)
    conn.execute(text(f"DELETE FROM email_verifications WHERE user_id IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM property_access WHERE staff_id IN ({mine})"), d)
    conn.execute(text(f"UPDATE property_access SET granted_by = NULL WHERE granted_by IN ({mine})"), d)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), d)
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr("app.routers.users.send_verification_email", lambda to, link: None)
    monkeypatch.setattr("app.residents.send_invite", lambda found, link: True)
    try:
        with get_engine().begin() as conn:
            clean(conn)
            other = conn.execute(text("SELECT id FROM properties WHERE id <> 1 AND archived_at IS NULL ORDER BY id LIMIT 1")).scalar_one()
            only_b = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'plumbing') "
                                       "RETURNING id"), {"n": COMPANY}).scalar_one()
            conn.execute(text("INSERT INTO company_properties (company_id, property_id) VALUES (:c, :p)"),
                         {"c": only_b, "p": other})
            serves_a = conn.execute(text("SELECT company_id FROM company_properties WHERE property_id = 1 "
                                         "AND company_id <> :c LIMIT 1"), {"c": only_b}).scalar_one()
            ids = {}
            for name, role, prop, company in (("admin-a", "admin", 1, None), ("staff-a", "staff", 1, None),
                                              ("staff-b", "staff", other, None), ("manager", "manager", None, None),
                                              ("contractor-b", "contractor", None, only_b)):
                ids[name] = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, "
                                              "company_id) VALUES (:e, :p, :r, true, :c) RETURNING id"),
                                         {"e": name + DOMAIN, "p": hash_password(PASSWORD), "r": role,
                                          "c": company}).scalar_one()
                if prop:
                    conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:s, :p)"),
                                 {"s": ids[name], "p": prop})
            unit = conn.execute(text(
                "SELECT u.unit_no FROM units u WHERE u.property_id = 1 AND NOT EXISTS (SELECT 1 FROM resident_profiles rp "
                "WHERE rp.unit_id = u.id AND rp.moved_out_at IS NULL) ORDER BY u.id DESC LIMIT 1")).scalar_one()
    except OperationalError:
        pytest.skip("Database not running")
    yield {"ids": ids, "other": other, "only_b": only_b, "serves_a": serves_a, "unit": unit}
    with get_engine().begin() as conn:
        clean(conn)


def login(name):
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": name + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


def resident(unit, email="new-resident"):
    return {"unit_no": unit, "full_name": "Test Resident", "email": email + DOMAIN, "phone": PHONE, "occupant": "owner"}


def test_only_the_jmb_admin_adds_residents(world):
    assert login("manager").post("/residents", json=resident(world["unit"])).status_code == 403
    assert login("staff-a").post("/residents", json=resident(world["unit"])).status_code == 403
    admin = login("admin-a")
    made = admin.post("/residents", json=resident(world["unit"]))
    assert made.status_code == 201
    manager = login("manager")
    assert manager.get("/residents").status_code == 409  # FR-55: no property open yet (all-properties overview)
    assert manager.post("/properties/select", json={"property_id": 1}).status_code == 200
    assert manager.get("/residents").status_code == 200  # inside the property: can see the list...
    assert manager.post(f"/residents/{made.json()['id']}/move-out").status_code == 403  # ...but not change it
    assert admin.post(f"/residents/{made.json()['id']}/move-out").status_code == 200


def test_admin_adds_staff_and_contractors_only_for_their_own_property(world):
    admin = login("admin-a")
    assert admin.post("/users", json={"email": "s1" + DOMAIN, "role": "staff", "property_id": 1}).status_code == 201
    assert admin.post("/users", json={"email": "s2" + DOMAIN, "role": "staff",
                                      "property_id": world["other"]}).status_code == 404
    assert admin.post("/users", json={"email": "c1" + DOMAIN, "role": "contractor",
                                      "company_id": world["serves_a"]}).status_code == 201
    assert admin.post("/users", json={"email": "c2" + DOMAIN, "role": "contractor",
                                      "company_id": world["only_b"]}).status_code == 403
    assert admin.post("/users", json={"email": "a1" + DOMAIN, "role": "admin"}).status_code == 403
    assert world["only_b"] not in [c["id"] for c in admin.get("/users/companies").json()]


def test_admin_sees_and_changes_only_their_own_property(world):
    admin, ids = login("admin-a"), world["ids"]
    seen = {u["id"] for u in admin.get("/users").json()}
    assert ids["staff-a"] in seen and ids["admin-a"] in seen
    assert ids["staff-b"] not in seen and ids["contractor-b"] not in seen and ids["manager"] not in seen
    assert admin.post(f"/users/{ids['staff-b']}/deactivate").status_code == 404
    assert admin.post(f"/users/{ids['contractor-b']}/deactivate").status_code == 404
    assert admin.post(f"/users/{ids['staff-b']}/email", json={"email": "x" + DOMAIN}).status_code == 404
    rows = {u["id"]: u for u in admin.get("/users").json()}
    assert rows[ids["staff-a"]]["can_change"] and not rows[ids["admin-a"]]["can_change"]
    assert admin.post(f"/users/{ids['staff-a']}/deactivate").status_code == 204


def test_admin_cannot_take_over_another_admins_login(world):
    with get_engine().begin() as conn:
        other_admin = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                                        "VALUES (:e, :p, 'admin', true) RETURNING id"),
                                   {"e": "admin-a2" + DOMAIN, "p": hash_password(PASSWORD)}).scalar_one()
        conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:s, 1)"), {"s": other_admin})
    admin = login("admin-a")
    assert admin.post(f"/users/{other_admin}/email", json={"email": "thief" + DOMAIN}).status_code == 403
    assert admin.post(f"/users/{other_admin}/unlock").status_code == 403
    assert login("manager").post(f"/users/{other_admin}/email", json={"email": "moved" + DOMAIN}).status_code == 200


def test_manager_adds_every_kind_of_account(world):
    manager = login("manager")
    for role, extra in (("staff", {"property_id": world["other"]}), ("admin", {"property_id": world["other"]}),
                        ("manager", {}), ("contractor", {"company_id": world["only_b"]})):
        assert manager.post("/users", json={"email": "m-" + role + DOMAIN, "role": role, **extra}).status_code == 201
    seen = {u["id"] for u in manager.get("/users").json()}
    assert set(world["ids"].values()) <= seen


def test_a_contractor_shared_with_other_properties_is_the_managers(world):
    admin = login("admin-a")
    made = admin.post("/users", json={"email": "shared" + DOMAIN, "role": "contractor", "company_id": world["serves_a"]})
    assert made.status_code == 201  # may add a login for a company serving their property...
    shared = made.json()["id"]
    many = len(get_engine().connect().execute(text("SELECT property_id FROM company_properties WHERE company_id = :c"),
                                              {"c": world["serves_a"]}).all())
    row = next(u for u in admin.get("/users").json() if u["id"] == shared)
    if many > 1:  # ...but a company that also serves other properties stays with the management company
        assert not row["can_change"]
        assert admin.post(f"/users/{shared}/deactivate").status_code == 404
    assert login("manager").post(f"/users/{shared}/deactivate").status_code == 204
