"""FR-58: properties record their state, city and postcode, and the HQ map groups them by state.

A new property must name one of Malaysia's 16 states and federal territories; a wrong postcode is refused; an edit
that leaves the state out keeps it; and the HQ dashboard (portfolio) and its CSV carry the state, so a property
added in a new state appears on the map at once. Uses the Docker database (skipped if down); cleans up afterwards.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.malaysia import STATES
from app.security.passwords import hash_password

CODE = "TEST-STATE"
DOMAIN = "@test-property-states.fixflow.test"
PASSWORD = "Test-Password-2026"


def clean(conn):
    conn.execute(text("DELETE FROM fee_settings WHERE property_id IN (SELECT id FROM properties WHERE code = :c)"),
                 {"c": CODE})
    conn.execute(text("DELETE FROM audit_log WHERE actor_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                 {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM properties WHERE code = :c"), {"c": CODE})


@pytest.fixture
def manager():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                              "VALUES (:e, :p, 'manager', true)"), {"e": "hq" + DOMAIN, "p": hash_password(PASSWORD)})
    except OperationalError:
        pytest.skip("Database not running")
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": "hq" + DOMAIN, "password": PASSWORD}).status_code == 200
    yield client
    with get_engine().begin() as conn:
        clean(conn)


def test_states_list_matches_malaysia():
    assert len(STATES) == 16 and {"Sabah", "Sarawak", "Kuala Lumpur", "Labuan", "Putrajaya"} <= set(STATES)


def test_new_property_needs_a_state_and_appears_under_it(manager):
    base = {"code": CODE, "name": "State Test Residence", "kind": "condominium"}
    assert manager.post("/properties", json=base).status_code == 422  # no state
    assert manager.post("/properties", json={**base, "state": "Atlantis"}).status_code == 422
    assert manager.post("/properties", json={**base, "state": "Perak", "postcode": "3000"}).status_code == 422
    made = manager.post("/properties", json={**base, "state": "Perak", "city": " Ipoh ", "postcode": "30000",
                                             "latitude": 4.5975, "longitude": 101.0901})
    assert made.status_code == 200, made.text
    assert (made.json()["state"], made.json()["city"], made.json()["postcode"]) == ("Perak", "Ipoh", "30000")
    pid = made.json()["id"]

    # Left out = unchanged; an empty state is refused; a new state moves it.
    kept = manager.post(f"/properties/{pid}", json={"name": "State Test Residence", "kind": "condominium", "active": True})
    assert kept.json()["state"] == "Perak"
    assert manager.post(f"/properties/{pid}", json={"name": "State Test Residence", "kind": "condominium",
                                                    "active": True, "state": None}).status_code == 422
    moved = manager.post(f"/properties/{pid}", json={"name": "State Test Residence", "kind": "condominium",
                                                     "active": True, "state": "Johor", "city": "Johor Bahru"})
    assert (moved.json()["state"], moved.json()["city"]) == ("Johor", "Johor Bahru")

    row = next(r for r in manager.get("/portfolio").json()["properties"] if r["id"] == pid)
    assert row["state"] == "Johor" and row["city"] == "Johor Bahru" and "blocks" in row
    csv = manager.get("/portfolio.csv").text
    assert "State,City" in csv.splitlines()[0] and "State Test Residence,condominium,Johor,Johor Bahru" in csv
