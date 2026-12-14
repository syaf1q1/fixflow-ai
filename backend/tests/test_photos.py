"""FR-03, NFR-03: photos are JPEG/PNG only, at most 5 MB, saved under a random name, and attached correctly.

Telegram is replaced by a fake download, so these tests need no phone. Uses the Docker database (skipped if down).
"""

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import photos, ratelimit
from app.bot import handlers
from app.bot.handlers import MESSAGES
from app.bot.telegram_api import FileTooLarge
from app.db import get_engine

RESIDENT = 900000041  # fake Telegram user id
UNIT = "B-17-01"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
GIF = b"GIF89a" + b"0" * 100


# ---------- checks that need no database ----------

def test_image_type_reads_the_first_bytes_not_the_name():
    assert photos.image_type(JPEG) == "jpg"
    assert photos.image_type(PNG) == "png"
    assert photos.image_type(GIF) is None
    assert photos.image_type(b"<script>alert(1)</script>") is None


def test_saved_photos_get_random_names_and_delete_is_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(photos, "UPLOAD_DIR", tmp_path)
    first, second = photos.save_photo(JPEG), photos.save_photo(JPEG)
    assert first != second and first.endswith(".jpg")
    assert (tmp_path / first).read_bytes() == JPEG
    photos.delete_photo("../../" + first)  # a path is reduced to the plain file name
    assert not (tmp_path / first).exists()
    with pytest.raises(ValueError):
        photos.save_photo(GIF)


# ---------- the bot, with a fake Telegram download ----------

def clean(conn):
    mine = "SELECT id FROM residents WHERE telegram_user_id = :t"
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN "
                      f"(SELECT id FROM complaints WHERE resident_id IN ({mine}))"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE resident_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})


@pytest.fixture
def bot(tmp_path, monkeypatch):
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(
                text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                     "SELECT id, :t, :t FROM units WHERE unit_no = :u"),
                {"t": RESIDENT, "u": UNIT},
            )
    except OperationalError:
        pytest.skip("Database not running")
    monkeypatch.setattr(photos, "UPLOAD_DIR", tmp_path)
    downloads = {"data": JPEG, "calls": 0}

    async def fake_download(file_id, max_bytes):
        downloads["calls"] += 1
        if isinstance(downloads["data"], Exception):
            raise downloads["data"]
        return downloads["data"]

    monkeypatch.setattr(handlers, "download_file", fake_download)
    yield downloads, tmp_path
    with get_engine().begin() as conn:
        clean(conn)


def photo_message(caption=None, file_size=50_000):
    message = {"photo": [{"file_id": "small", "file_size": 1_000}, {"file_id": "big", "file_size": file_size}]}
    if caption:
        message["caption"] = caption
    return message


def send_photo(message, telegram_id=RESIDENT):
    return asyncio.run(handlers.handle_photo(message, telegram_id))


def latest_complaint():
    with get_engine().connect() as conn:
        return conn.execute(
            text("SELECT c.id, c.text, c.photo_path FROM complaints c JOIN residents r ON r.id = c.resident_id "
                 "WHERE r.telegram_user_id = :t ORDER BY c.id DESC LIMIT 1"),
            {"t": RESIDENT},
        ).first()


def test_photo_with_caption_makes_a_new_complaint(bot):
    _, folder = bot
    reply = send_photo(photo_message("Siling bocor di koridor / ceiling leaking in the corridor"))
    row = latest_complaint()
    assert reply == MESSAGES["received"].format(ticket=handlers.ticket_no(row.id))
    assert row.photo_path and (folder / row.photo_path).read_bytes() == JPEG


def test_photo_without_caption_joins_the_recent_complaint(bot):
    _, folder = bot
    with get_engine().begin() as conn:
        handlers.reply_for(conn, RESIDENT, RESIDENT, "Lif blok B rosak / lift block B broken")
    reply = send_photo(photo_message())
    row = latest_complaint()
    assert reply == MESSAGES["photo_added"].format(ticket=handlers.ticket_no(row.id))
    assert (folder / row.photo_path).exists()


def test_photo_without_caption_and_no_recent_complaint_is_not_kept(bot):
    _, folder = bot
    assert send_photo(photo_message()) == MESSAGES["photo_needs_text"]
    assert list(folder.iterdir()) == []


def test_too_big_photo_is_refused_before_downloading(bot):
    downloads, folder = bot
    assert send_photo(photo_message("big photo", file_size=6 * 1024 * 1024)) == MESSAGES["photo_too_big"]
    assert downloads["calls"] == 0
    downloads["data"] = FileTooLarge()  # Telegram said small, but the download is too big
    assert send_photo(photo_message("lying size")) == MESSAGES["photo_too_big"]
    assert list(folder.iterdir()) == []


def test_wrong_file_type_is_refused(bot):
    downloads, folder = bot
    downloads["data"] = GIF
    assert send_photo(photo_message("animated gif")) == MESSAGES["photo_bad_type"]
    assert list(folder.iterdir()) == [] and latest_complaint() is None


def test_unregistered_user_cannot_send_photos(bot):
    downloads, _ = bot
    assert send_photo(photo_message("hello"), telegram_id=900000049) == MESSAGES["not_registered"]
    assert downloads["calls"] == 0


def test_files_are_refused_with_a_hint(monkeypatch):
    sent = []

    async def fake_send(chat_id, message):
        sent.append(message)

    monkeypatch.setattr(handlers, "send_message", fake_send)
    ratelimit.reset(RESIDENT)
    update = {"message": {"chat": {"id": RESIDENT, "type": "private"}, "from": {"id": RESIDENT},
                          "document": {"file_id": "x", "mime_type": "application/pdf"}}}
    asyncio.run(handlers.handle_update(update))
    ratelimit.reset(RESIDENT)
    assert sent == [MESSAGES["send_as_photo"]]
