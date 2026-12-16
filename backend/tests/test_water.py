"""Improvement guide item 6 (FR-43): water bills from meter readings.

Guide test: a reading rising from 120 to 135 m³ gives 15 m³; the charge follows the configured rate; a property
where residents pay the water company directly gets no JMB water bill. Uses months in 2031 so real readings are never
touched; everything made here is removed and the settings are put back afterwards.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

DOMAIN = "@test-water.fixflow.test"
PASSWORD = "Test-Password-2026"


def clean(conn):
    readings = "SELECT id FROM water_readings WHERE period >= '2031-01-01'"
    conn.execute(text(f"DELETE FROM water_reading_changes WHERE reading_id IN ({readings})"))
    conn.execute(text("DELETE FROM water_readings WHERE period >= '2031-01-01'"))
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def clients():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            saved = conn.execute(text("SELECT water_managed, water_tier1_m3, water_tier1_rate, water_tier2_rate, "
                                      "water_minimum_rm FROM fee_settings WHERE id = 1")).one()
            conn.execute(text("UPDATE fee_settings SET water_managed = true, water_tier1_m3 = 20, water_tier1_rate = 0.57, "
                              "water_tier2_rate = 1.03, water_minimum_rm = 6.00 WHERE id = 1"))
            for role in ("staff", "admin"):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                                  "VALUES (:e, :p, :r, true)"), {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role})
    except OperationalError:
        pytest.skip("Database not running")
    out = {}
    for role in ("staff", "admin"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
        out[role] = client
    yield out
    with get_engine().begin() as conn:
        clean(conn)
        conn.execute(text("UPDATE fee_settings SET water_managed = :m, water_tier1_m3 = :t, water_tier1_rate = :r1, "
                          "water_tier2_rate = :r2, water_minimum_rm = :mn WHERE id = 1"),
                     {"m": saved.water_managed, "t": saved.water_tier1_m3, "r1": saved.water_tier1_rate,
                      "r2": saved.water_tier2_rate, "mn": saved.water_minimum_rm})


def read(client, unit, period, current, previous=None):
    body = {"unit": unit, "period": period, "current_m3": current}
    if previous is not None:
        body["previous_m3"] = previous
    return client.post("/water/readings", json=body)


def test_guide_120_to_135_and_direct_billing(clients):
    staff, admin = clients["staff"], clients["admin"]
    bill = read(staff, "A-03-01", "2031-01", "135", previous="120").json()
    assert (bill["previous_m3"], bill["current_m3"], bill["consumption_m3"]) == ("120.0", "135.0", "15.0")
    assert bill["amount_rm"] == "8.55" and bill["status"] == "draft" and bill["flag"] is None  # 15 × RM 0.57
    issued = staff.post(f"/water/readings/{bill['id']}/issue", json={}).json()
    assert issued["status"] == "issued"
    # Next month starts from 135 by itself; 30 m³ = 20 × 0.57 + 10 × 1.03 = RM 21.70.
    assert read(staff, "A-03-01", "2031-02", "165").json()["amount_rm"] == "21.70"
    # Direct billing: the JMB makes no water bill at all.
    assert admin.post("/water/settings", json={"water_managed": False}).json()["water_managed"] is False
    refused = read(staff, "A-03-02", "2031-01", "50", previous="40")
    assert refused.status_code == 409 and "directly" in refused.json()["detail"]
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM water_readings w JOIN units u ON u.id = w.unit_id "
                                 "WHERE u.unit_no = 'A-03-02' AND w.period >= '2031-01-01'")).scalar() == 0


def test_flags_corrections_and_checks(clients):
    staff = clients["staff"]
    zero = read(staff, "A-03-03", "2031-01", "40", previous="40").json()
    assert zero["flag"].startswith("No water used") and zero["amount_rm"] == "6.00"  # the minimum charge
    assert staff.post(f"/water/readings/{zero['id']}/issue", json={}).status_code == 422  # flagged: needs a note
    fixed = staff.post(f"/water/readings/{zero['id']}/correct", json={"current_m3": "52", "reason": "Misread the meter"})
    assert fixed.json()["consumption_m3"] == "12.0" and fixed.json()["flag"] is None and fixed.json()["changes"] == 1
    with get_engine().connect() as conn:
        change = conn.execute(text("SELECT old_current, new_current, reason FROM water_reading_changes "
                                   "WHERE reading_id = :i"), {"i": zero["id"]}).one()
    assert (str(change.old_current), str(change.new_current), change.reason) == ("40.0", "52.0", "Misread the meter")
    assert staff.post(f"/water/readings/{zero['id']}/issue", json={}).json()["status"] == "issued"
    assert staff.post(f"/water/readings/{zero['id']}/correct", json={"current_m3": "60", "reason": "Late"}).status_code == 409
    big = read(staff, "A-03-03", "2031-02", "90").json()  # 38 m³ after 12 m³: more than double
    assert "double" in big["flag"]
    assert staff.post(f"/water/readings/{big['id']}/issue", json={"checked_note": "Leak found and fixed"}).json()["status"] == "issued"
    assert read(staff, "A-03-04", "2031-01", "10", previous="20").status_code == 422  # backwards
    assert read(staff, "A-03-04", "2031-01", "10").status_code == 422  # first reading needs the previous one
    assert read(staff, "C-03-04", "2031-01", "10", previous="5").status_code == 404
    assert read(staff, "A-03-03", "2031-02", "95").status_code == 409  # one reading per unit and month
    assert staff.post("/water/settings", json={"water_managed": True}).status_code == 403  # admin only
    assert TestClient(app).get("/water/readings", params={"period": "2031-01"}).status_code == 401
