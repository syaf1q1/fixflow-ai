"""FR-31: forgot password, the admin changing an account's email, and the demo inbox script.

Uses the Docker database and Redis (skipped when the database is not running). Test accounts use
@test-acct.fixflow.test and are deleted afterwards. No email is sent: the senders are replaced by fakes.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import demo_emails, ratelimit
from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

DOMAIN = "@test-acct.fixflow.test"
PASSWORD = "Test-Password-2026"
NEW_PASSWORD = "Another-Password-2026"


@pytest.fixture(scope="module")
def db():
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("Database not running (docker compose ... up -d db)")
    yield get_engine()
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM property_access WHERE staff_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                     {"d": "%" + DOMAIN})
        conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def outbox(monkeypatch):
    """Collects the emails instead of sending them.

    With real SMTP in .env (SMTP_USER set), HuniOne never mails a reserved test domain like @test-acct.fixflow.test.
    These fake senders deliver nowhere, so the tests let every address through (one test turns it off again)."""
    monkeypatch.setattr("app.routers.auth.can_deliver", lambda address: True)
    sent: list[dict[str, str]] = []
    monkeypatch.setattr("app.routers.auth.send_password_reset_email", lambda to, link: sent.append({"to": to, "link": link}))
    monkeypatch.setattr("app.routers.users.send_verification_email", lambda to, link: sent.append({"to": to, "link": link}))
    return sent


def make_user(engine, name: str, role: str = "staff") -> tuple[int, str]:
    email = name + DOMAIN
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM property_access WHERE staff_id IN (SELECT id FROM staff_users WHERE email = :e)"),
                     {"e": email})
        conn.execute(text("DELETE FROM staff_users WHERE email = :e"), {"e": email})
        user_id = conn.execute(
            text("INSERT INTO staff_users (email, password_hash, role, email_verified) VALUES (:e, :p, :r, true) "
                 "RETURNING id"),
            {"e": email, "p": hash_password(PASSWORD), "r": role},
        ).scalar_one()
        if role in ("staff", "admin"):  # both work in Residensi: a JMB admin manages only their own property's staff
            conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:u, 1)"), {"u": user_id})
    clear_reset_limit(email)
    return user_id, email


def clear_reset_limit(email: str) -> None:
    import hashlib

    try:
        ratelimit._client().delete("ff:reset:" + hashlib.sha256(email.encode()).hexdigest())
    except Exception:  # noqa: BLE001 - Redis down: the limit is skipped anyway
        pass


def login(client: TestClient, email: str, password: str):
    return client.post("/auth/login", json={"email": email, "password": password})


def token_from(link: str) -> str:
    return link.split("token=")[1].split("&")[0]


# ---------- forgot password ----------

def test_unknown_email_gets_the_same_answer_and_no_email(db, outbox):
    client = TestClient(app)
    _, known = make_user(db, "known")
    unknown = client.post("/auth/forgot-password", json={"email": "nobody" + DOMAIN})
    real = client.post("/auth/forgot-password", json={"email": known})
    assert unknown.status_code == real.status_code == 200
    assert unknown.json() == real.json()  # the page cannot tell which emails have accounts
    assert [m["to"] for m in outbox] == [known]


def test_reset_link_sets_a_new_password_once(db, outbox):
    client = TestClient(app)
    _, email = make_user(db, "forgot")
    assert client.post("/auth/forgot-password", json={"email": email.upper()}).status_code == 200
    link = outbox[-1]["link"]
    assert "/verify-email?token=" in link and link.endswith("&reset=1")

    token = token_from(link)
    assert client.post("/auth/verify-email", json={"token": token, "password": "short"}).status_code == 422
    assert client.post("/auth/verify-email", json={"token": token, "password": NEW_PASSWORD}).status_code == 204
    assert client.post("/auth/verify-email", json={"token": token, "password": NEW_PASSWORD}).status_code == 400
    assert login(client, email, PASSWORD).status_code == 401
    assert login(client, email, NEW_PASSWORD).status_code == 200


def test_reset_link_expires_after_30_minutes(db, outbox):
    client = TestClient(app)
    user_id, email = make_user(db, "expired")
    client.post("/auth/forgot-password", json={"email": email})
    with db.connect() as conn:
        minutes = conn.execute(
            text("SELECT extract(epoch FROM expires_at - created_at) / 60 FROM email_verifications "
                 "WHERE user_id = :u AND used_at IS NULL"), {"u": user_id}
        ).scalar_one()
    assert 29 <= minutes <= 31
    with db.begin() as conn:
        conn.execute(text("UPDATE email_verifications SET expires_at = now() - interval '1 minute' WHERE user_id = :u"),
                     {"u": user_id})
    response = client.post("/auth/verify-email", json={"token": token_from(outbox[-1]["link"]), "password": NEW_PASSWORD})
    assert response.status_code == 400
    assert "Forgot password" in response.json()["detail"]


def test_only_the_newest_link_works(db, outbox):
    client = TestClient(app)
    _, email = make_user(db, "twice")
    client.post("/auth/forgot-password", json={"email": email})
    client.post("/auth/forgot-password", json={"email": email})
    first, second = token_from(outbox[-2]["link"]), token_from(outbox[-1]["link"])
    assert client.post("/auth/verify-email", json={"token": first, "password": NEW_PASSWORD}).status_code == 400
    assert client.post("/auth/verify-email", json={"token": second, "password": NEW_PASSWORD}).status_code == 204


def test_reset_also_unlocks_a_locked_account(db, outbox):
    client = TestClient(app)
    _, email = make_user(db, "locked")
    for _ in range(5):
        login(client, email, "wrong-password-123")
    assert login(client, email, PASSWORD).status_code == 423
    client.post("/auth/forgot-password", json={"email": email})
    client.post("/auth/verify-email", json={"token": token_from(outbox[-1]["link"]), "password": NEW_PASSWORD})
    assert login(client, email, NEW_PASSWORD).status_code == 200


def test_at_most_3_reset_emails_per_hour(db, outbox):
    try:
        ratelimit._client().ping()
    except Exception:  # noqa: BLE001
        pytest.skip("Redis not running")
    client = TestClient(app)
    _, email = make_user(db, "flood")
    answers = {client.post("/auth/forgot-password", json={"email": email}).json()["detail"] for _ in range(5)}
    assert len(answers) == 1  # the 4th and 5th look the same to the person asking...
    assert len(outbox) == 3  # ...but send nothing
    clear_reset_limit(email)


def test_no_reset_email_to_an_address_that_cannot_receive_mail(db, outbox, monkeypatch):
    monkeypatch.setattr("app.routers.auth.can_deliver", lambda address: False)  # e.g. @fixflow.test with Gmail SMTP
    client = TestClient(app)
    _, email = make_user(db, "nomail")
    assert client.post("/auth/forgot-password", json={"email": email}).status_code == 200
    assert outbox == []


def test_a_mail_error_does_not_break_the_answer(db, monkeypatch):
    def broken(to, link):
        raise OSError("SMTP down")

    monkeypatch.setattr("app.routers.auth.send_password_reset_email", broken)
    _, email = make_user(db, "smtpdown")
    assert TestClient(app).post("/auth/forgot-password", json={"email": email}).status_code == 200


# ---------- admin changes an email ----------

def admin_client(db) -> tuple[TestClient, int]:
    admin_id, admin_email = make_user(db, "admin", "admin")
    client = TestClient(app)
    assert login(client, admin_email, PASSWORD).status_code == 200
    return client, admin_id


def test_admin_changes_an_email_and_the_new_address_must_be_verified(db, outbox):
    client, _ = admin_client(db)
    user_id, old = make_user(db, "moving")
    new = "moved" + DOMAIN
    response = client.post(f"/users/{user_id}/email", json={"email": " Moved" + DOMAIN.upper() + " "})
    assert response.status_code == 200
    assert response.json()["email"] == new and response.json()["email_verified"] is False
    assert outbox[-1]["to"] == new

    person = TestClient(app)
    assert login(person, old, PASSWORD).status_code == 401  # the old address no longer logs in
    assert login(person, new, PASSWORD).status_code == 403  # the new one must be verified first
    token = token_from(outbox[-1]["link"])
    assert person.post("/auth/verify-email", json={"token": token, "password": NEW_PASSWORD}).status_code == 204
    assert login(person, new, NEW_PASSWORD).status_code == 200


def test_change_email_refuses_bad_requests(db, outbox):
    client, admin_id = admin_client(db)
    user_id, email = make_user(db, "stay")
    _, taken = make_user(db, "taken")
    assert client.post(f"/users/{user_id}/email", json={"email": "not-an-email"}).status_code == 422
    assert client.post(f"/users/{user_id}/email", json={"email": email}).status_code == 422
    assert client.post(f"/users/{user_id}/email", json={"email": taken}).status_code == 409
    assert client.post(f"/users/{admin_id}/email", json={"email": "me2" + DOMAIN}).status_code == 409
    assert client.post("/users/999999999/email", json={"email": "ghost" + DOMAIN}).status_code == 404
    assert outbox == []


def test_only_admins_can_change_emails(db, outbox):
    user_id, _ = make_user(db, "target")
    _, staff_email = make_user(db, "plainstaff")
    staff = TestClient(app)
    login(staff, staff_email, PASSWORD)
    assert staff.post(f"/users/{user_id}/email", json={"email": "hijack" + DOMAIN}).status_code == 403
    assert TestClient(app).post(f"/users/{user_id}/email", json={"email": "hijack" + DOMAIN}).status_code == 401


def test_a_mail_error_keeps_the_old_email(db, monkeypatch):
    def broken(to, link):
        raise OSError("SMTP down")

    client, _ = admin_client(db)
    monkeypatch.setattr("app.routers.users.send_verification_email", broken)
    user_id, email = make_user(db, "keep")
    assert client.post(f"/users/{user_id}/email", json={"email": "lost" + DOMAIN}).status_code == 502
    with db.connect() as conn:
        row = conn.execute(text("SELECT email, email_verified FROM staff_users WHERE id = :u"), {"u": user_id}).one()
    assert tuple(row) == (email, True)


# ---------- demo inbox script ----------

def test_inbox_addresses():
    assert demo_emails.inbox_address("admin@fixflow.test", "me@gmail.com") == "me+admin@gmail.com"
    assert demo_emails.inbox_address("lift@contractors.fixflow.test", "me@gmail.com") == "me+lift@gmail.com"
    pairs = demo_emails.plan(["staff@fixflow.test"], "me@gmail.com")
    assert pairs == [("staff@fixflow.test", "me+staff@gmail.com")]
    assert demo_emails.plan(["staff@fixflow.test"], "me@gmail.com", back=True) == [("me+staff@gmail.com", "staff@fixflow.test")]


@pytest.mark.parametrize("bad", ["me+x@gmail.com", "not an email", "a@b"])
def test_demo_inbox_must_be_one_plain_address(monkeypatch, bad):
    monkeypatch.setenv("DEMO_INBOX", bad)
    with pytest.raises(SystemExit):
        demo_emails.demo_inbox()


def test_switch_moves_accounts_there_and_back(db):
    _, first = make_user(db, "one")
    _, second = make_user(db, "two")
    inbox = "demo" + DOMAIN
    make_user(db, "demo+two")  # already taken: "two" must be skipped, never merged
    with db.begin() as conn:
        lines = demo_emails.switch(conn, demo_emails.plan([first, second, "missing" + DOMAIN], inbox))
    assert lines[0].startswith("  done") and "skip" in lines[1] and "no such account" in lines[2]
    with db.begin() as conn:
        emails = set(conn.execute(text("SELECT email FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN}).scalars())
        assert "demo+one" + DOMAIN in emails and first not in emails and second in emails
        demo_emails.switch(conn, demo_emails.plan([first], inbox, back=True))
        assert conn.execute(text("SELECT 1 FROM staff_users WHERE email = :e"), {"e": first}).first()


def test_the_website_is_allowed_to_call_the_new_endpoints():
    """The browser asks first (CORS preflight). Only GET and POST are allowed, so these must be POST."""
    from app.config import load_settings

    client = TestClient(app)
    for path in ("/auth/forgot-password", "/users/1/email"):
        response = client.options(path, headers={"Origin": load_settings().web_base_url,
                                                 "Access-Control-Request-Method": "POST",
                                                 "Access-Control-Request-Headers": "content-type"})
        assert response.status_code == 200, path
