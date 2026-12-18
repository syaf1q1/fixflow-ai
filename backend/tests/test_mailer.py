"""The mailer logs in only over an encrypted connection, and Mailpit (no login) still works."""

from html import escape
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app import booking_sync, mailer, residents


class FakeSMTP:
    calls: list[str] = []

    def __init__(self, host, port, timeout):
        FakeSMTP.calls = [f"connect {host}:{port}"]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self, context):
        FakeSMTP.calls.append("starttls")

    def login(self, user, password):
        FakeSMTP.calls.append(f"login {user}")

    def send_message(self, message):
        FakeSMTP.calls.append(f"send to {message['To']}")


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    for name in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_TLS"):
        monkeypatch.delenv(name, raising=False)


def test_mailpit_default_has_no_login_and_no_tls():
    mailer.send_email("a@fixflow.test", "Hi", "Body")
    assert FakeSMTP.calls == ["connect 127.0.0.1:1025", "send to a@fixflow.test"]


def test_real_smtp_encrypts_before_login(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "sender@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password-for-test")
    monkeypatch.setenv("SMTP_TLS", "true")
    mailer.send_email("a@example.com", "Hi", "Body")
    assert FakeSMTP.calls == ["connect smtp.example.com:587", "starttls", "login sender@example.com", "send to a@example.com"]


def test_password_is_never_sent_without_tls(monkeypatch):
    monkeypatch.setenv("SMTP_USER", "sender@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password-for-test")
    with pytest.raises(mailer.MailSettingsError):
        mailer.send_email("a@example.com", "Hi", "Body")


def test_user_without_password_is_refused(monkeypatch):
    monkeypatch.setenv("SMTP_USER", "sender@example.com")
    monkeypatch.setenv("SMTP_TLS", "true")
    with pytest.raises(mailer.MailSettingsError):
        mailer.send_email("a@example.com", "Hi", "Body")


@pytest.mark.parametrize("office", ["Residensi", "Taman Bunga Raya", "Taman Seri Murni", "E & O <Park>"])
def test_resident_invitation_uses_the_residents_property(monkeypatch, office):
    send = Mock()
    monkeypatch.setattr(residents, "can_deliver", lambda address: True)
    monkeypatch.setattr(residents, "send_email", send)
    profile = {"email": "resident@fixflow.test", "property": office, "unit_no": "C-01-02", "full_name": "A & B <Test>"}
    link = "https://fixflow.test/resident-verify?token=test&lang=en"
    assert residents.send_invite(profile, link)
    send.assert_called_once()
    to, _, text, html = send.call_args.args
    assert send.call_args.args[1] == "HuniOne: confirm your resident details"
    assert "HuniOne" in html and "HuniOne" in text
    assert to == profile["email"] and link in text and office in text
    assert escape(office) in html and "A &amp; B &lt;Test&gt;" in html and "<Test>" not in html
    assert f'href="{escape(link)}"' in html and "Confirm my details" in html
    for message in (text, html):
        assert "C-01-02" in message and "7 days" in message and "Share my phone number" in message
        assert "Residensi Contoh" not in message
        if office != "Residensi":
            assert "Residensi" not in message


def test_shared_email_has_neutral_branding():
    text, html = mailer.layout("Reset your password", ["Example"], button=("Reset", "https://fixflow.test/reset"))
    assert "Residensi" not in text + html
    assert "#0749ed" not in html and "#202329" in html and "#ffb329" in html
    assert "<img" not in html and "<script" not in html


def test_booking_gmail_and_smtp_share_the_same_design(monkeypatch):
    gmail, smtp = Mock(), Mock()
    monkeypatch.setattr(booking_sync, "execute", gmail)
    monkeypatch.setattr(booking_sync, "send_email", smtp)
    monkeypatch.setattr(booking_sync, "_card", lambda conn, booking_id: "Booking <1>\nRoom A & B")
    row = SimpleNamespace(id=12, email="resident@fixflow.test", facility="Hall", property="Taman Bunga Raya")
    for connected in (True, False):
        monkeypatch.setattr(booking_sync, "composio_ready", Mock(return_value=connected))
        booking_sync.email_confirmation(None, row)
    smtp.assert_called_once()
    gmail.assert_called_once()
    to, subject, plain, html = smtp.call_args.args
    slug, message, _ = gmail.call_args.args
    assert slug == "GMAIL_SEND_EMAIL" and message["is_html"]
    assert message["recipient_email"] == to == row.email and message["subject"] == subject
    assert message["body"] == html and "Booking &lt;1&gt;<br>Room A &amp; B" in html
    assert row.property in html and "Booking <1>\nRoom A & B" in plain
