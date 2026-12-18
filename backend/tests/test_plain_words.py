"""FR-50: residents write (or speak) normally instead of typing /commands; voice notes are written down by the AI.
The word rules need no database; the voice test uses the Docker database (skipped if down), fakes Telegram and the
transcription (no OpenAI call, nothing sent) and removes what it made."""

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.ai import booking_agent, voice
from app.bot import handlers
from app.bot.words import to_command
from app.db import get_engine

TG = 900000231


@pytest.mark.parametrize("words, command", [
    ("hi", "/help"), ("Assalamualaikum", "/help"), ("help", "/help"), ("menu", "/help"),
    ("my tickets", "/status"), ("Check my complaint status", "/status"), ("aduan saya", "/status"),
    ("status", "/status"), ("my bookings", "/bookings"), ("tempahan saya", "/bookings"),
    ("Cancel my booking BK-000012 please", "/cancel BK-000012"), ("batal bk12", "/cancel BK-000012"),
    ("how much do I owe?", "/fees"), ("berapa yuran saya", "/fees"), ("my maintenance fee balance", "/fees"),
    ("guardhouse number", "/contact"), ("nombor telefon pejabat pengurusan", "/contact"),
    ("what are the office hours", "/contact"), ("any announcements?", "/announcements"), ("pengumuman", "/announcements"),
    ("I want to talk to staff about FF-000123", "/staff FF-000123"), ("hantar FF-123 kepada staf", "/staff FF-000123"),
    ("renovation", "/renovate"), ("nak buat ubahsuai dapur", "/renovate"), ("stop", "/stop"), ("tak jadi", "/stop"),
])
def test_plain_words_become_commands(words, command):
    assert to_command(words) == command


@pytest.mark.parametrize("words", [
    "Paip bocor di dapur", "Lif blok A rosak sejak pagi", "My water bill is wrong, the reading is too high",
    "The guardhouse is not answering the phone", "Security guard sleeping at night again",
    "Neighbour renovation very noisy at 11 pm", "Aircond office lobby rosak", "FF-000123 still not fixed",
    "Fire in my unit, help", "Ada asap dan bau terbakar, tolong", "Book bbq this saturday evening for 15 people",
    "1", "2 masih bocor", "Boleh saya dapat kebenaran khas untuk renovate hari Ahad?", "Can I renovate on Sunday", "Thank you", "The announcement board glass is broken",
])
def test_problems_bookings_and_feedback_are_not_commands(words):
    assert to_command(words) is None


@pytest.fixture
def resident():
    try:
        with get_engine().begin() as conn:
            conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": TG})
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) SELECT id, :t, :t "
                              "FROM units WHERE property_id = 1 ORDER BY id LIMIT 1 OFFSET 42"), {"t": TG})
    except OperationalError:
        pytest.skip("Database not running")
    booking_agent.end_session(TG)
    yield
    with get_engine().begin() as conn:
        ids = "(SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t)"
        conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN {ids}"), {"t": TG})  # noqa: S608
        conn.execute(text(f"DELETE FROM complaints WHERE id IN {ids}"), {"t": TG})  # noqa: S608
        conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": TG})
    booking_agent.end_session(TG)


def test_voice_notes_are_written_down_and_handled_like_text(resident, monkeypatch):
    sent, complaints, heard = [], [], iter(["My tickets", "Paip bocor di bawah sinki dapur", None])

    async def fake_send(chat_id, message):
        sent.append(message)

    async def fake_typing(chat_id):
        return None

    async def fake_download(file_id, max_bytes):
        return b"OggS fake audio"

    async def fake_ai(chat_id, complaint_id, complaint_text, *more):
        complaints.append(complaint_text)

    monkeypatch.setattr(handlers, "send_message", fake_send)
    monkeypatch.setattr(handlers, "send_typing", fake_typing)
    monkeypatch.setattr(handlers, "download_file", fake_download)
    monkeypatch.setattr(handlers, "run_ai_and_reply", fake_ai)
    monkeypatch.setattr(handlers, "check_message", lambda telegram_user_id: "ok")
    monkeypatch.setattr(voice, "transcribe", lambda audio, name: next(heard))

    def note(seconds=5):
        return {"message": {"chat": {"id": TG, "type": "private"}, "from": {"id": TG},
                            "voice": {"file_id": "x", "duration": seconds, "file_size": 9000}}}

    asyncio.run(handlers.handle_update(note()))  # "My tickets" -> the status list, not a complaint
    assert sent[0] == handlers.MESSAGES["voice_heard"].format(words="My tickets") and not complaints
    asyncio.run(handlers.handle_update(note()))  # a spoken complaint becomes a ticket with the written words
    assert complaints == ["Paip bocor di bawah sinki dapur"]
    asyncio.run(handlers.handle_update(note()))  # the AI could not hear it
    assert sent[-1] == handlers.MESSAGES["voice_failed"]
    asyncio.run(handlers.handle_update(note(seconds=300)))  # too long: not downloaded or sent to the AI
    assert sent[-1] == handlers.MESSAGES["voice_too_long"]
