"""FR-45: the management company above the JMBs, the landed estates, and contractor contracts.

- The two demo estates exist: Taman Seri Murni (semi-D, 40 houses) and Taman Bunga Raya (terrace, 72 houses), with
  their own fee settings (no JMB water bills) and facilities.
- A JMB admin works on their own property only: not another property's tickets, not the portfolio, properties or
  contracts, and cannot add JMB admins or managers. The manager sees every property in the portfolio.
- A ticket can only go to a company contracted for its property with a contract running today.
- An escalation tells the ticket's JMB admins and the managers, not the JMB admins of other properties.
- python -m app.make_manager makes the first manager (invite link) or promotes an existing account.
Uses the Docker database (skipped if down). Everything made here is removed afterwards; emails are captured.
"""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import escalation, make_manager
from app.db import get_engine
from app.main import app
from app.maintenance import today
from app.security.passwords import hash_password

DOMAIN = "@test-management.fixflow.test"
PASSWORD = "Test-Password-2026"
RESIDENT = 900000181  # fake Telegram user id, in Taman Bunga Raya
COMPANY = "Management Test Landscaping Sdn Bhd"


def clean(conn):
    mine = ("SELECT c.id FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
            "WHERE r.telegram_user_id = :t OR c.text LIKE 'Management test%'")
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM jobs WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM email_verifications WHERE user_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                 {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


def estate(code):
    with get_engine().connect() as conn:
        return conn.execute(text("SELECT id FROM properties WHERE code = :c"), {"c": code}).scalar_one()


@pytest.fixture
def world(monkeypatch):
    sent = []
    monkeypatch.setattr(escalation, "send_email", lambda to, subject, body, html=None: sent.append(to))
    monkeypatch.setattr(escalation, "can_deliver", lambda address: address.endswith(DOMAIN))
    try:
        with get_engine().begin() as conn:
            clean(conn)
            ids = {}
            for name, role in (("manager", "manager"), ("jmb", "admin"), ("terrace-jmb", "admin")):
                ids[name] = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                                              "VALUES (:e, :p, :r, true) RETURNING id"),
                                         {"e": name + DOMAIN, "p": hash_password(PASSWORD), "r": role}).scalar_one()
            terrace = conn.execute(text("SELECT id FROM properties WHERE code = 'BUNGA-RAYA'")).scalar_one()
            conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:a, 1), (:b, :t)"),
                         {"a": ids["jmb"], "b": ids["terrace-jmb"], "t": terrace})
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) SELECT id, :r, :r "
                              "FROM units WHERE property_id = :t AND unit_no = 'A-01-07'"), {"r": RESIDENT, "t": terrace})
            ticket = conn.execute(text(
                "INSERT INTO complaints (resident_id, text, status, route, complaint_type, location) "
                "SELECT id, 'Management test: lampu jalan rosak depan rumah', 'open', 'staff', 'electrical', "
                "'common_area' FROM residents WHERE telegram_user_id = :r RETURNING id"), {"r": RESIDENT}).scalar_one()
    except OperationalError:
        pytest.skip("Database not running")
    clients = {}
    for name in ("manager", "jmb", "terrace-jmb"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": name + DOMAIN, "password": PASSWORD}).status_code == 200
        clients[name] = client
    yield {**clients, "ids": ids, "ticket": ticket, "terrace": terrace, "sent": sent}
    with get_engine().begin() as conn:
        clean(conn)


def test_demo_estates_exist_with_their_own_settings():
    with get_engine().connect() as conn:
        rows = conn.execute(text(
            "SELECT p.code, p.kind, (SELECT count(*) FROM units u WHERE u.property_id = p.id) AS houses, "
            "f.water_managed, f.monthly_fee_rm, (SELECT count(*) FROM facilities x WHERE x.property_id = p.id AND x.code IN ('hall', 'court')) AS fac "
            "FROM properties p JOIN fee_settings f ON f.property_id = p.id WHERE p.code IN ('SERI-MURNI', 'BUNGA-RAYA') "
            "ORDER BY p.code")).all()
    assert [(r.code, r.kind, r.houses, r.water_managed, r.fac) for r in rows] == [
        ("BUNGA-RAYA", "terrace", 72, False, 2), ("SERI-MURNI", "semi_d", 40, False, 2)]


def test_a_jmb_admin_works_on_their_own_property_only(world):
    jmb, manager, ticket = world["jmb"], world["manager"], world["ticket"]
    assert [p["id"] for p in jmb.get("/properties/mine").json()["properties"]] == [1]
    assert jmb.get(f"/complaints/{ticket}").status_code == 404  # a terrace ticket
    for path in ("/portfolio", "/contractors", "/properties"):
        assert jmb.get(path).status_code == 403
    assert jmb.post("/users", json={"email": "x" + DOMAIN, "role": "admin"}).status_code == 403
    assert jmb.post("/users", json={"email": "y" + DOMAIN, "role": "manager"}).status_code == 403
    # The management company sees every property, the estates too.
    rows = {r["code"]: r for r in manager.get("/portfolio").json()["properties"]}
    assert {"RESIDENSI", "SERI-MURNI", "BUNGA-RAYA"} <= set(rows) and rows["BUNGA-RAYA"]["open"] >= 1
    assert rows["BUNGA-RAYA"]["jmb_admins"] >= 1
    assert manager.get(f"/complaints/{ticket}").status_code == 200
    # Landed houses: street-row-house numbers work in the unit history of the estate.
    manager.post("/properties/select", json={"property_id": world["terrace"]})
    assert [t["id"] for t in manager.get("/units/A-01-07/history").json()["tickets"]] == [ticket]


def test_only_contracted_companies_get_jobs(world):
    manager, terrace, ticket = world["manager"], world["terrace"], world["ticket"]
    made = manager.post("/contractors", json={
        "name": COMPANY, "trade": "electrical", "contract_start": (today() - timedelta(days=30)).isoformat(),
        "contract_end": (today() + timedelta(days=10)).isoformat(), "property_ids": [terrace]}).json()
    assert made["contract"] == "ends soon" and made["property_ids"] == [terrace]
    names = [c["name"] for c in manager.get(f"/complaints/{ticket}/companies").json()]
    assert COMPANY in names and "Contoh Lif Services Sdn Bhd" not in names  # no lift company in a terrace estate
    # The contract has ended: no longer offered, and assigning is refused.
    expired = {**made, "contract_start": (today() - timedelta(days=60)).isoformat(),
               "contract_end": (today() - timedelta(days=1)).isoformat()}
    assert manager.post(f"/contractors/{made['id']}", json=expired).json()["contract"] == "expired"
    assert COMPANY not in [c["name"] for c in manager.get(f"/complaints/{ticket}/companies").json()]
    refused = manager.post(f"/complaints/{ticket}/assign", json={"company_id": made["id"]})
    assert refused.status_code == 422 and "contracted" in refused.json()["detail"]
    bad = manager.post(f"/contractors/{made['id']}", json={**expired, "contract_end": "2000-01-01"})
    assert bad.status_code == 422


def test_escalation_tells_the_right_jmb_and_the_managers(world):
    answer = world["manager"].post(f"/complaints/{world['ticket']}/escalate", json={"reason": "Street light out a week"})
    assert answer.status_code == 200
    assert sorted(world["sent"]) == sorted(["manager" + DOMAIN, "terrace-jmb" + DOMAIN])  # not Residensi's JMB


def test_make_manager_invites_or_promotes(world, monkeypatch):
    invited = []
    monkeypatch.setattr(make_manager, "send_verification_email", lambda to, link: invited.append((to, link)))
    message = make_manager.make_manager("boss" + DOMAIN)
    assert "Manager account made" in message and invited[0][0] == "boss" + DOMAIN and invited[0][1].startswith("http")
    assert "now a manager" in make_manager.make_manager("jmb" + DOMAIN)
    with get_engine().connect() as conn:
        roles = dict(conn.execute(text("SELECT email, role FROM staff_users WHERE email IN (:a, :b)"),
                                  {"a": "boss" + DOMAIN, "b": "jmb" + DOMAIN}).all())
    assert roles == {"boss" + DOMAIN: "manager", "jmb" + DOMAIN: "manager"}
    with pytest.raises(ValueError):
        make_manager.make_manager("not an email")
