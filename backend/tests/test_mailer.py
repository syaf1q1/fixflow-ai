"""The mailer logs in only over an encrypted connection, and Mailpit (no login) still works."""

import pytest

from app import mailer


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
