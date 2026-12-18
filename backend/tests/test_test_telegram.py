"""FR-53: Fake Telegram, a separate testing website at /fake-telegram. Pretend residents chat with the SAME bot code;
nothing reaches Telegram; it is off unless FAKE_TELEGRAM=on and only answers this computer. Uses the Docker database
and Redis (skipped if down)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.bot import fake_telegram, handlers, telegram_api
from app.db import get_engine
from app.main import app
from app.routers import test_telegram


@pytest.fixture
def local(monkeypatch):
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("Database not running")
    # the real send functions (conftest makes them no-ops): test accounts must never reach Telegram
    monkeypatch.setattr(handlers, "send_message", telegram_api.send_message)
    monkeypatch.setattr(handlers, "send_keyboard", telegram_api.send_keyboard)
    monkeypatch.setattr(handlers, "send_typing", telegram_api.send_typing)
    monkeypatch.setattr(handlers, "check_message", lambda telegram_user_id: "ok")

    def no_http(*args, **kwargs):
        raise AssertionError("a test account reached the Telegram API")

    monkeypatch.setattr(telegram_api, "_url", no_http)
    monkeypatch.setenv("FAKE_TELEGRAM", "on")
    monkeypatch.setattr(test_telegram, "LOCAL", test_telegram.LOCAL | {"testclient"})  # TestClient's address
    made = []
    yield made
    for number in made:
        fake_telegram.forget(number)
    # Only the accounts this test made: the tester's own Fake Telegram residents (and mock residents) must stay.
    ids = [fake_telegram.account_id(n) for n in made]
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE resident_profiles SET resident_id = NULL WHERE resident_id IN "
                          "(SELECT id FROM residents WHERE telegram_user_id = ANY(:t))"), {"t": ids})
        conn.execute(text("DELETE FROM residents WHERE telegram_user_id = ANY(:t) AND id NOT IN "
                          "(SELECT resident_id FROM complaints WHERE resident_id IS NOT NULL) AND id NOT IN "
                          "(SELECT resident_id FROM bookings WHERE resident_id IS NOT NULL)"), {"t": ids})


def test_a_test_resident_chats_with_the_real_bot_without_telegram(local):
    client = TestClient(app)
    page = client.get("/fake-telegram")
    assert page.status_code == 200 and "Fake Telegram" in page.text  # its own website, no staff login
    number = client.post("/fake-telegram/api", json={"name": "Pytest resident"}).json()["number"]
    local.append(number)
    chat = client.post(f"/fake-telegram/api/{number}/send", json={"kind": "text", "text": "/start"}).json()
    assert chat[0]["from"] == "resident" and chat[0]["text"] == "/start"
    assert chat[-1]["from"] == "bot" and chat[-1]["share_phone"] is True  # the welcome with the Share button
    assert "Share my phone number" in chat[-1]["text"]
    chat = client.post(f"/fake-telegram/api/{number}/send", json={"kind": "contact", "phone": "+60 12-999 0000"}).json()
    assert chat[-1]["from"] == "bot"  # unknown number: told to ask the office, still nothing sent to Telegram
    listed = client.get("/fake-telegram/api").json()["accounts"]
    assert any(a["number"] == number and a["name"] == "Pytest resident" for a in listed)
    assert client.delete(f"/fake-telegram/api/{number}/messages").json() == {"cleared": True}
    assert client.get(f"/fake-telegram/api/{number}/messages").json() == []


def test_off_by_default_and_only_on_this_computer(local, monkeypatch):
    monkeypatch.setattr(test_telegram, "LOCAL", {"127.0.0.1"})
    assert TestClient(app).get("/fake-telegram/api").status_code == 403  # another computer: no
    monkeypatch.setenv("FAKE_TELEGRAM", "off")
    assert TestClient(app).get("/fake-telegram").status_code == 404  # switched off: the site does not exist


def test_test_account_ids_can_never_be_real_telegram_users():
    assert fake_telegram.account_id(1) == 2**52 + 1 and fake_telegram.is_fake(2**52 + 1)
    assert not fake_telegram.is_fake(8_123_456_789)  # a real (today: about 10 digits) Telegram ID
    with pytest.raises(ValueError):
        fake_telegram.account_id(1000)


def test_unread_badges_count_bot_messages_until_the_chat_is_opened(local):
    client = TestClient(app)
    number = client.post("/fake-telegram/api", json={"name": "Pytest unread"}).json()["number"]
    local.append(number)
    client.get(f"/fake-telegram/api/{number}/messages")  # opened once: nothing unread
    fake_telegram.bot_said(fake_telegram.account_id(number), "Staff reply 1")
    fake_telegram.bot_said(fake_telegram.account_id(number), "Booking confirmed")
    mine = next(a for a in client.get("/fake-telegram/api").json()["accounts"] if a["number"] == number)
    assert mine["unread"] == 2 and client.get("/fake-telegram/api/unread").json()["unread"] >= 2
    client.get(f"/fake-telegram/api/{number}/messages", params={"peek": True})  # background check: still unread
    assert next(a for a in client.get("/fake-telegram/api").json()["accounts"] if a["number"] == number)["unread"] == 2
    client.get(f"/fake-telegram/api/{number}/messages")  # opening the conversation marks it read
    assert next(a for a in client.get("/fake-telegram/api").json()["accounts"] if a["number"] == number)["unread"] == 0
