"""Login, lockout, roles and email verification through the real API and the Docker database.

Skipped when the database is not running. Test accounts use @test-auth.fixflow.test and are deleted afterwards.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

DOMAIN = "@test-auth.fixflow.test"
PASSWORD = "Test-Password-2026"


@pytest.fixture(scope="module")
def db():
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("Database not running (docker compose ... up -d db)")
    yield get_engine()
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
        conn.execute(text("DELETE FROM contractor_companies WHERE name = 'Test Co (auth tests)'"))


def make_user(engine, name: str, role: str, verified: bool = True) -> str:
    email = name + DOMAIN
    with engine.begin() as conn:
        company = None
        if role == "contractor":
            company = conn.execute(
                text("INSERT INTO contractor_companies (name, trade) VALUES ('Test Co (auth tests)', 'general') "
                     "ON CONFLICT (name) DO UPDATE SET trade = 'general' RETURNING id")
            ).scalar_one()
        conn.execute(text("DELETE FROM staff_users WHERE email = :e"), {"e": email})
        conn.execute(
            text("INSERT INTO staff_users (email, password_hash, role, company_id, email_verified) "
                 "VALUES (:e, :p, :r, :c, :v)"),
            {"e": email, "p": hash_password(PASSWORD), "r": role, "c": company, "v": verified},
        )
    return email


def login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def test_login_sets_a_safe_cookie_and_me_works(db):
    email = make_user(db, "staff1", "staff")
    client = TestClient(app)
    assert client.get("/auth/me").status_code == 401
    response = login(client, email.upper())  # email is not case sensitive
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/auth/me").json()["email"] == email
    client.post("/auth/logout")
    assert client.get("/auth/me").status_code == 401


def test_wrong_email_and_wrong_password_get_the_same_message(db):
    email = make_user(db, "staff2", "staff")
    client = TestClient(app)
    unknown = login(client, "nobody" + DOMAIN)
    wrong = login(client, email, "Wrong-Password-1")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


def test_five_wrong_tries_lock_the_account(db):
    email = make_user(db, "staff3", "staff")
    client = TestClient(app)
    codes = [login(client, email, "Wrong-Password-1").status_code for _ in range(5)]
    assert codes == [401, 401, 401, 401, 423]
    assert login(client, email).status_code == 423  # even the right password waits 15 minutes


def test_unverified_account_cannot_log_in(db):
    email = make_user(db, "staff4", "staff", verified=False)
    assert login(TestClient(app), email).status_code == 403


def test_roles_are_checked_on_the_server(db):
    staff, contractor = TestClient(app), TestClient(app)
    login(staff, make_user(db, "staff5", "staff"))
    login(contractor, make_user(db, "contractor1", "contractor"))
    assert contractor.get("/complaints").status_code == 403
    assert contractor.get("/users").status_code == 403
    assert staff.get("/jobs").status_code == 403
    assert staff.get("/users").status_code == 403
    assert TestClient(app).get("/complaints").status_code == 401


def test_admin_invite_and_one_time_email_link(db, monkeypatch):
    sent = {}
    monkeypatch.setattr("app.routers.users.send_verification_email", lambda to, link: sent.update(to=to, link=link))
    admin = TestClient(app)
    login(admin, make_user(db, "admin1", "admin"))
    new_email = "invited" + DOMAIN
    assert admin.post("/users", json={"email": new_email, "role": "staff"}).status_code == 201
    assert admin.post("/users", json={"email": new_email, "role": "staff"}).status_code == 409
    assert admin.post("/users", json={"email": "c" + DOMAIN, "role": "contractor"}).status_code == 422
    assert sent["to"] == new_email
    token = sent["link"].split("token=")[1]

    client = TestClient(app)
    assert client.post("/auth/verify-email", json={"token": token, "password": "short"}).status_code == 422
    assert client.post("/auth/verify-email", json={"token": token, "password": PASSWORD}).status_code == 204
    assert client.post("/auth/verify-email", json={"token": token, "password": PASSWORD}).status_code == 400
    assert login(client, new_email).status_code == 200
