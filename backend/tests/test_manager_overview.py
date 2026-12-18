"""FR-55: the management company's own dashboard. It starts with NO property open (all properties), property pages
answer 409 until it opens one, "Back to Portfolio" and every new login forget the choice, the map gets each property's
location and colour, and the comparison exports as CSV. JMB accounts still open their own property at once.
Uses the Docker database (skipped if down)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.routers.management import map_status
from app.security.passwords import hash_password

DOMAIN = "@test-manager-overview.fixflow.test"
PASSWORD = "Test-Password-2026"


def clean(conn):
    mine = "SELECT id FROM staff_users WHERE email LIKE :d"
    d = {"d": "%" + DOMAIN}
    conn.execute(text(f"DELETE FROM audit_log WHERE actor_id IN ({mine}) AND actor_type IN ('manager', 'admin')"), d)
    conn.execute(text(f"DELETE FROM property_access WHERE staff_id IN ({mine})"), d)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), d)


@pytest.fixture
def accounts():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            for role in ("manager", "admin"):
                staff_id = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                                             "VALUES (:e, :p, :r, true) RETURNING id"),
                                        {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role}).scalar_one()
                if role == "admin":
                    conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:s, 1)"), {"s": staff_id})
    except OperationalError:
        pytest.skip("Database not running")
    yield
    with get_engine().begin() as conn:
        clean(conn)


def login(role, client=None):
    client = client or TestClient(app)
    assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


def test_manager_starts_on_all_properties_and_must_choose_one(accounts):
    manager = login("manager")
    mine = manager.get("/properties/mine").json()
    assert mine["current"] is None and len(mine["properties"]) >= 1
    assert manager.get("/complaints").status_code == 409  # nothing property-specific until one is opened
    assert manager.post("/complaints", json={"unit_no": "A-01-01", "text": "Paip bocor"}).status_code == 409
    assert manager.post("/properties/select", json={"property_id": 1}).status_code == 200
    assert manager.get("/properties/mine").json()["current"]["id"] == 1
    assert manager.get("/complaints").status_code == 200
    assert manager.post("/properties/clear").json() == {"cleared": True}  # Back to Portfolio
    assert manager.get("/complaints").status_code == 409


def test_a_new_login_never_keeps_the_last_property(accounts):
    manager = login("manager")
    manager.post("/properties/select", json={"property_id": 1})
    manager.post("/auth/logout")
    login("manager", manager)  # same browser
    assert manager.get("/properties/mine").json()["current"] is None


def test_jmb_admin_still_opens_their_own_property(accounts):
    admin = login("admin")
    assert admin.get("/properties/mine").json()["current"]["id"] == 1
    assert admin.get("/complaints").status_code == 200
    assert admin.post("/properties/clear").status_code == 403  # Back to Portfolio is the manager's
    assert admin.get("/portfolio").status_code == 403 and admin.get("/portfolio.csv").status_code == 403


def test_map_and_comparison_export(accounts):
    manager = login("manager")
    data = manager.get("/portfolio").json()
    residensi = next(p for p in data["properties"] if p["code"] == "RESIDENSI")
    assert residensi["latitude"] and residensi["longitude"] and residensi["status"] in ("ok", "attention", "emergency")
    assert data["totals"]["properties"] == len(data["properties"])
    export = manager.get("/portfolio.csv")
    assert export.status_code == 200 and export.headers["content-type"].startswith("text/csv")
    lines = export.text.lstrip("\ufeff").splitlines()
    assert lines[0].startswith("Property,Type,State,City,Units/houses,Open tickets") and len(lines) == len(data["properties"]) + 1
    # An invited staff account needs a property when the manager has none open
    assert manager.post("/users", json={"email": "new" + DOMAIN, "role": "staff"}).status_code == 422


def test_marker_colours():
    base = {"active": True, "emergency": 0, "overdue": 0, "maintenance_late": 0}
    assert map_status(base) == "ok"
    assert map_status({**base, "overdue": 2}) == "attention" and map_status({**base, "maintenance_late": 1}) == "attention"
    assert map_status({**base, "emergency": 1, "overdue": 3}) == "emergency"
    assert map_status({**base, "active": False, "emergency": 1}) == "inactive"
