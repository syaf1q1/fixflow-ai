"""FR-47: residents added by the office, confirmed by an email link, linked in Telegram by their own phone number.

- The office adds name, email, phone and unit; wrong phone, unknown unit or a phone already in use are refused.
- The email page shows the details (phone masked) and confirms them; an old or wrong link does nothing.
- "Share my phone number": only the sender's own contact counts; before the email is confirmed the bot says so; after,
  the Telegram account is linked to the unit and property; another Telegram account cannot take the same number.
- Another property's office cannot see or change the resident. Moving out ends bot access and keeps the history, and
  the same Telegram account can register again for a new home.
Uses the Docker database (skipped if down). Everything made here is removed afterwards; no email is sent.
"""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import residents
from app.bot.handlers import MESSAGES, contact_reply, find_resident, reply_for
from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

DOMAIN = "@test-residents.fixflow.test"
PASSWORD = "Test-Password-2026"
TG_A, TG_B = 900000201, 900000202
PHONE = "012-999 0001"  # stored as 60129990001
PHONE_2 = "+60 12 999 0002"


def clean(conn):
    ids = list(conn.execute(text("SELECT resident_id FROM resident_profiles WHERE email LIKE :d AND resident_id IS NOT NULL "
                                 "UNION SELECT id FROM residents WHERE telegram_user_id IN (:a, :b)"),
                            {"d": "%" + DOMAIN, "a": TG_A, "b": TG_B}).scalars())
    conn.execute(text("DELETE FROM resident_profiles WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM residents WHERE id = ANY(:i)"), {"i": ids})
    conn.execute(text("DELETE FROM property_access WHERE staff_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                 {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


def contact(user_id, phone, sender=None):
    return {"contact": {"user_id": user_id, "phone_number": phone}, "from": {"id": sender or user_id}}


@pytest.fixture
def world(monkeypatch):
    mails = []
    monkeypatch.setattr(residents, "can_deliver", lambda address: True)
    monkeypatch.setattr(residents, "send_email", lambda to, subject, body, html=None: mails.append((to, body)))
    try:
        with get_engine().begin() as conn:
            clean(conn)
            terrace = conn.execute(text("SELECT id FROM properties WHERE code = 'BUNGA-RAYA'")).scalar_one()
            for name, pid in (("office", 1), ("terrace-office", terrace)):
                uid = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                                        "VALUES (:e, :p, 'admin', true) RETURNING id"),
                                   {"e": name + DOMAIN, "p": hash_password(PASSWORD)}).scalar_one()
                conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:u, :p)"),
                             {"u": uid, "p": pid})
    except OperationalError:
        pytest.skip("Database not running")
    clients = {}
    for name in ("office", "terrace-office"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": name + DOMAIN, "password": PASSWORD}).status_code == 200
        clients[name] = client
    clients["terrace-office"].post("/properties/select", json={"property_id": terrace})
    yield {**clients, "mails": mails}
    with get_engine().begin() as conn:
        clean(conn)


def token_from(mail_body):
    return re.search(r"resident-verify\?token=([A-Za-z0-9_-]+)", mail_body).group(1)


def test_phone_numbers_are_normalised():
    assert residents.normalise_phone("012-345 6789") == "60123456789"
    assert residents.normalise_phone("+60 12 345 6789") == "60123456789"
    assert residents.normalise_phone("60123456789") == "60123456789"
    assert residents.normalise_phone("12345") is None
    assert residents.masked("60123456789") == "+60 12-*** 6789"


def test_register_by_email_and_phone(world):
    office = world["office"]
    bad = {"unit_no": "A-01-03", "full_name": "Aminah Test", "email": "aminah" + DOMAIN, "phone": "123"}
    assert office.post("/residents", json=bad).status_code == 422
    assert office.post("/residents", json={**bad, "phone": PHONE, "unit_no": "Z-99-99"}).status_code == 422
    added = office.post("/residents", json={**bad, "phone": PHONE, "occupant": "tenant"})
    assert added.status_code == 201, added.text
    assert added.json()["status"] == "email_sent" and added.json()["phone"] == "+60129990001"
    assert office.post("/residents", json={**bad, "email": "other" + DOMAIN, "phone": "60129990001"}).status_code == 409
    to, body = world["mails"][0]
    assert to == "aminah" + DOMAIN and "A-01-03" in body
    token = token_from(body)

    with get_engine().begin() as conn:  # the button before the email is confirmed
        reply, keep = contact_reply(conn, contact(TG_A, "60129990001"), TG_A, TG_A)
        assert reply == MESSAGES["phone_not_confirmed"] and not keep
        assert contact_reply(conn, contact(TG_B, "60129990001", sender=TG_A), TG_A, TG_A)[0] == MESSAGES["phone_not_yours"]

    assert office.post("/residents/verify/details", json={"token": "x" * 40}).status_code == 404
    details = office.post("/residents/verify/details", json={"token": token}).json()
    assert details["full_name"] == "Aminah Test" and details["phone"] == "+60 12-*** 0001" and not details["confirmed"]
    assert TestClient(app).post("/residents/verify", json={"token": token}).json()["confirmed"] is True

    with get_engine().begin() as conn:
        reply, _ = contact_reply(conn, contact(TG_A, "+60129990001"), TG_A, TG_A)
        assert "A-01-03" in reply and "Residensi" in reply
        found = find_resident(conn, TG_A)
        assert found["unit_no"] == "A-01-03"
        assert conn.execute(text("SELECT u.property_id FROM residents r JOIN units u ON u.id = r.unit_id "
                                 "WHERE r.telegram_user_id = :t"), {"t": TG_A}).scalar() == 1
        assert reply_for(conn, TG_A, TG_A, "/start") == MESSAGES["already_registered"].format(unit="A-01-03")
        # someone else's Telegram cannot take this number
        assert contact_reply(conn, contact(TG_B, "60129990001"), TG_B, TG_B)[0] == MESSAGES["phone_unknown"]
        assert find_resident(conn, TG_B) is None

    listed = office.get("/residents").json()["items"]
    assert [r["status"] for r in listed if r["email"] == "aminah" + DOMAIN] == ["connected"]


def test_other_property_and_moving_out(world):
    office, terrace = world["office"], world["terrace-office"]
    first = office.post("/residents", json={"unit_no": "B-02-01", "full_name": "Ravi Test", "email": "ravi" + DOMAIN,
                                            "phone": PHONE_2}).json()
    token = token_from(world["mails"][0][1])
    assert TestClient(app).post("/residents/verify", json={"token": token}).status_code == 200
    with get_engine().begin() as conn:
        contact_reply(conn, contact(TG_B, "60129990002"), TG_B, TG_B)
        assert find_resident(conn, TG_B)["unit_no"] == "B-02-01"

    assert all(r["id"] != first["id"] for r in terrace.get("/residents").json()["items"])  # not their property
    assert terrace.post(f"/residents/{first['id']}/move-out").status_code == 404
    assert office.post(f"/residents/{first['id']}/move-out").status_code == 200
    assert office.post(f"/residents/{first['id']}/move-out").status_code == 409
    with get_engine().begin() as conn:
        assert find_resident(conn, TG_B) is None                                     # the bot no longer knows them
        assert reply_for(conn, TG_B, TG_B, "/start") == MESSAGES["welcome"]
    assert TestClient(app).post("/residents/verify", json={"token": token}).status_code == 404  # link dead too

    # a new home in Taman Bunga Raya: the same number and Telegram account register again
    terrace.post("/residents", json={"unit_no": "C-02-12", "full_name": "Ravi Test", "email": "ravi2" + DOMAIN,
                                     "phone": PHONE_2})
    TestClient(app).post("/residents/verify", json={"token": token_from(world["mails"][-1][1])})
    with get_engine().begin() as conn:
        reply, _ = contact_reply(conn, contact(TG_B, "60129990002"), TG_B, TG_B)
        assert "C-02-12" in reply and "Taman Bunga Raya" in reply
