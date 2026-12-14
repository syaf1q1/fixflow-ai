"""Day 5: security tests that attack the running API the way an outsider would (NFR-01, 03, 04, 06, 07).

Other security tests live next to the feature they protect (see docs/TESTING.md, section 1):
another resident's tickets (test_complaints_bot, test_staff_renovate_bot), wrong codes and floods (test_registration,
test_ratelimit), roles (test_auth_api, test_jobs), passwords and lockout (test_passwords, test_lockout).
"""

import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.bot.handlers import reply_for
from app.config import load_settings
from app.db import get_engine
from app.main import app
from app.routers import telegram as telegram_router
from app.security.passwords import hash_password

ROOT = Path(__file__).resolve().parents[2]
RESIDENT = 900000095
UNIT = "B-12-05"
DOMAIN = "@test-security.fixflow.test"
PASSWORD = "Test-Password-2026"
ATTACKS = [
    "Robert'); DROP TABLE complaints;--",
    "1 OR 1=1; UPDATE staff_users SET role='admin'",
    "<script>alert('x')</script><img src=x onerror=alert(1)>",
    "{{ constructor.constructor('alert(1)')() }}",
    "%' OR '%'='",
]


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM audit_log WHERE target IN (SELECT 'complaint:' || id FROM ({mine}) x)"),
                 {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def db():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                              "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": RESIDENT, "u": UNIT})
            conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                              "VALUES (:e, :p, 'staff', true)"), {"e": "staff" + DOMAIN, "p": hash_password(PASSWORD)})
    except OperationalError:
        pytest.skip("Database not running")
    yield
    with get_engine().begin() as conn:
        clean(conn)


def staff_client():
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": "staff" + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


# ---- NFR-04: SQL injection is stored and shown as plain text ----

@pytest.mark.parametrize("attack", ATTACKS)
def test_attack_text_is_saved_and_returned_exactly_as_typed(db, attack):
    with get_engine().begin() as conn:
        reply_for(conn, RESIDENT, RESIDENT, attack)
        saved = conn.execute(text(
            "SELECT c.id, c.text FROM complaints c JOIN residents r ON r.id = c.resident_id "
            "WHERE r.telegram_user_id = :t ORDER BY c.id DESC LIMIT 1"), {"t": RESIDENT}).one()
    assert saved.text == attack
    page = staff_client().get(f"/complaints/{saved.id}").json()
    assert page["text"] == attack  # the website shows it with {{ }}, which escapes HTML
    with get_engine().begin() as conn:  # the tables are still there and nobody became admin
        assert conn.execute(text("SELECT count(*) FROM complaints")).scalar_one() > 0
        assert conn.execute(text("SELECT role FROM staff_users WHERE email = :e"),
                            {"e": "staff" + DOMAIN}).scalar_one() == "staff"


def test_search_box_treats_sql_and_wildcards_as_plain_text(db):
    with get_engine().begin() as conn:
        for attack in ATTACKS:
            reply_for(conn, RESIDENT, RESIDENT, attack)
    client = staff_client()
    for attack in ATTACKS:
        response = client.get("/complaints", params={"q": attack})
        assert response.status_code == 200
        found = [row["preview"] for row in response.json()]
        assert attack in found  # its own ticket is found ...
        assert all(attack.lower() in preview.lower() for preview in found)  # ... and nothing else ("match all")


def test_every_query_in_the_code_uses_parameters():
    """No f-string or + puts user values into SQL: f-strings in SQL may only insert fixed lists of columns."""
    allowed = {"where", "mine", "owned", "accounts", "name", "column"}
    for path in (ROOT / "backend" / "app").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r'text\(\s*f"[^"]*\{(\w+)', source):
            assert match.group(1) in allowed, f"{path.name}: f-string in SQL inserts {match.group(1)}"


# ---- NFR-01 / PDPA: the website never sends Telegram ids, names or phone numbers ----

def test_staff_api_never_returns_telegram_ids(db):
    with get_engine().begin() as conn:
        reply_for(conn, RESIDENT, RESIDENT, "Lampu tangga rosak")
    client = staff_client()
    rows = client.get("/complaints").json()
    mine = [r for r in rows if r["unit"] == UNIT]
    page = client.get(f"/complaints/{mine[0]['id']}").json()
    for data in (rows, page):
        assert str(RESIDENT) not in str(data)
        assert "telegram_" not in str(data).lower()


# ---- NFR-03: size limits on the website API ----

def test_oversized_input_is_refused(db):
    client = staff_client()
    with get_engine().begin() as conn:
        reply_for(conn, RESIDENT, RESIDENT, "Lampu tangga rosak")
    complaint_id = next(r["id"] for r in client.get("/complaints").json() if r["unit"] == UNIT)
    assert client.post(f"/complaints/{complaint_id}/message", json={"text": "x" * 1001}).status_code == 422
    assert client.get("/complaints", params={"q": "x" * 101}).status_code == 422
    assert TestClient(app).post("/auth/login", json={"email": "a" * 300 + "@x.com", "password": "x"}).status_code == 422


# ---- NFR-06: only Telegram can call the webhook ----

def test_webhook_needs_telegram_secret(monkeypatch):
    received = []

    async def fake_handle(update):
        received.append(update)

    monkeypatch.setattr(telegram_router, "handle_update", fake_handle)
    monkeypatch.setattr(telegram_router, "load_settings", lambda: SimpleNamespace(telegram_webhook_secret="s3cret-Value"))
    client = TestClient(app)
    update = {"update_id": 1, "message": {"text": "hi"}}
    assert client.post("/telegram/webhook", json=update).status_code == 403
    for wrong in ("wrong", "s3cret-value", "s3cret-Value "):
        assert client.post("/telegram/webhook", json=update,
                           headers={"X-Telegram-Bot-Api-Secret-Token": wrong}).status_code == 403
    assert received == []  # a fake request never reaches the bot code
    ok = client.post("/telegram/webhook", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret-Value"})
    assert ok.status_code == 200 and received == [update]


def test_webhook_is_closed_when_no_secret_is_set(monkeypatch):
    monkeypatch.setattr(telegram_router, "load_settings", lambda: SimpleNamespace(telegram_webhook_secret=""))
    response = TestClient(app).post("/telegram/webhook", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": ""})
    assert response.status_code == 403


# ---- Browser rules: only our website may call the API with the login cookie ----

def test_cors_allows_only_the_staff_website():
    client = TestClient(app)
    ours = load_settings().web_base_url
    good = client.options("/auth/me", headers={"Origin": ours, "Access-Control-Request-Method": "GET"})
    assert good.headers.get("access-control-allow-origin") == ours
    evil = client.options("/auth/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in evil.headers


def test_website_never_uses_v_html():
    """{{ }} escapes resident text; v-html would run it as HTML (stored XSS)."""
    for path in (ROOT / "frontend" / "app").rglob("*.vue"):
        assert not re.search(r"\sv-html\s*=", path.read_text(encoding="utf-8")), path.name


# ---- NFR-07: no secrets in Git ----

def _tracked_files():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available")
    return [line for line in out.splitlines() if line]


def test_secret_files_are_not_in_git():
    tracked = _tracked_files()
    assert ".env" not in tracked and not any(f.endswith("/.env") for f in tracked)
    assert not any(f.endswith(".local.csv") or "api_openai" in f.lower() for f in tracked)
    ignored = subprocess.run(["git", "check-ignore", ".env", "data/registration_codes.local.csv", "API_OPENAI.txt"],
                             cwd=ROOT, capture_output=True, text=True).stdout.split()
    assert len(ignored) == 3


def test_no_keys_or_tokens_in_tracked_files():
    patterns = {
        "OpenAI key": re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{20,}"),
        "Telegram bot token": re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"),
        "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    }
    for name in _tracked_files():
        path = ROOT / name
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".pdf", ".ico", ".pptx"} or not path.is_file():
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        for kind, pattern in patterns.items():
            assert not pattern.search(content), f"{kind} found in {name}"


def test_webhook_answers_telegram_even_when_the_bot_code_fails(monkeypatch, caplog):
    """Telegram resends anything that is not answered with 200, so a crash must not cause the same message twice."""

    async def broken(update):
        raise RuntimeError("https://api.telegram.org/bot123:SECRET/sendMessage failed")

    monkeypatch.setattr(telegram_router, "handle_update", broken)
    monkeypatch.setattr(telegram_router, "load_settings", lambda: SimpleNamespace(telegram_webhook_secret="s3cret-Value"))
    response = TestClient(app).post("/telegram/webhook", json={"update_id": 2},
                                    headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret-Value"})
    assert response.status_code == 200
    assert "RuntimeError" in caplog.text
    assert "SECRET" not in caplog.text  # only the error type is logged, never the URL with the bot token
