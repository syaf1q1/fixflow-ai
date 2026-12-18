"""FR-51/52: Mandarin and Tamil (English translation for staff and the AI, replies back in the resident's language,
emergencies caught in either), and the two transcription engines (OpenAI, local Whisper limited to 4 languages).
The translator and Whisper are fakes (no OpenAI call, no model download); Telegram is faked; everything is removed."""

import asyncio
import sys
import types

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.ai import booking_agent, translate, voice
from app.bot import handlers
from app.db import get_engine

TG = 900000241
ENGLISH = {"我家厨房水管漏水": "The water pipe in my kitchen is leaking",
           "我的投诉": "My complaints",
           "எங்கள் வீட்டில் பெரிய நெருப்பு": "There is a big fire in our house"}


def fake_translate(message_text, target):
    if target == "en":
        return ENGLISH.get(message_text), None
    return f"[{target}] {message_text[:30]}", None


@pytest.fixture
def bot(monkeypatch):
    try:
        with get_engine().begin() as conn:
            conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": TG})
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) SELECT id, :t, :t "
                              "FROM units WHERE property_id = 1 ORDER BY id LIMIT 1 OFFSET 43"), {"t": TG})
    except OperationalError:
        pytest.skip("Database not running")
    sent, seen_by_ai = [], []

    async def fake_send(chat_id, message):
        sent.append(message)

    def fake_workflow(complaint_id, complaint_text, logged_by_staff=False):
        seen_by_ai.append(complaint_text)
        return {"status": "staff", "urgency": "normal"}

    monkeypatch.setattr(handlers, "send_message", fake_send)
    monkeypatch.setattr(handlers, "process_complaint", fake_workflow)
    monkeypatch.setattr(handlers, "check_message", lambda telegram_user_id: "ok")
    monkeypatch.setattr(translate, "translate_chat", fake_translate)
    monkeypatch.setattr(translate, "_log", lambda *args, **kwargs: None)
    booking_agent.end_session(TG)
    yield sent, seen_by_ai
    with get_engine().begin() as conn:
        ids = "(SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t)"
        conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN {ids}"), {"t": TG})  # noqa: S608
        conn.execute(text(f"DELETE FROM complaints WHERE id IN {ids}"), {"t": TG})  # noqa: S608
        conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": TG})


def say(words):
    return {"message": {"chat": {"id": TG, "type": "private"}, "from": {"id": TG}, "text": words}}


def latest():
    with get_engine().connect() as conn:
        return conn.execute(text("SELECT c.text, c.text_en, c.language, c.urgency FROM complaints c JOIN residents r "
                                 "ON r.id = c.resident_id WHERE r.telegram_user_id = :t ORDER BY c.id DESC LIMIT 1"),
                            {"t": TG}).first()


def test_script_decides_the_language():
    assert translate.script_language("我家厨房水管漏水") == "zh"
    assert translate.script_language("என் வீட்டில் தண்ணீர் கசிவு") == "ta"
    assert translate.script_language("Paip bocor di dapur") is None  # Malay and English are never translated
    assert translate.script_language("Lift rosak, please fix") is None


def test_mandarin_complaint_is_translated_for_staff_and_answered_in_mandarin(bot):
    sent, seen_by_ai = bot
    asyncio.run(handlers.handle_update(say("我家厨房水管漏水")))
    row = latest()
    assert (row.text, row.text_en, row.language) == ("我家厨房水管漏水", ENGLISH["我家厨房水管漏水"], "zh")
    assert seen_by_ai == [ENGLISH["我家厨房水管漏水"]]  # the AI workflow reads the English
    assert sent[-1].startswith("Aduan anda telah diterima") and "\n\n🌐 [zh] " in sent[-1]


def test_tamil_emergency_found_in_the_translation_is_answered_first(bot):
    sent, seen_by_ai = bot
    asyncio.run(handlers.handle_update(say("எங்கள் வீட்டில் பெரிய நெருப்பு")))
    opening = handlers.MESSAGES["emergency"].split("{")[0]
    assert sent[0].startswith(opening) and "\n\n🌐 [ta]" in sent[0]  # the emergency answer first, in Tamil too
    assert latest().language == "ta"
    assert seen_by_ai == [ENGLISH["எங்கள் வீட்டில் பெரிய நெருப்பு"]]


def test_mandarin_plain_words_work_like_commands(bot):
    sent, _ = bot
    asyncio.run(handlers.handle_update(say("我的投诉")))  # "my complaints" -> the status list, not a new ticket
    assert latest() is None and sent


def test_failed_translation_still_saves_the_complaint(bot, monkeypatch):
    sent, seen_by_ai = bot
    monkeypatch.setattr(translate, "translate_chat", lambda message_text, target: (None, None))
    asyncio.run(handlers.handle_update(say("我家楼上很吵")))
    row = latest()
    assert row.text == "我家楼上很吵" and row.text_en is None and row.language == "zh"
    assert seen_by_ai == ["我家楼上很吵"] and sent[-1].startswith("Aduan anda telah diterima")


def test_local_whisper_only_picks_malay_english_mandarin_or_tamil(monkeypatch):
    assert voice.best_language({"ja": 0.8, "zh": 0.1, "ms": 0.05}) == "zh"
    assert voice.best_language({"hi": 0.9, "ta": 0.06, "en": 0.04}) == "ta"
    used = {}

    class Engine:
        dims = types.SimpleNamespace(n_mels=80)
        device = "cpu"

        def detect_language(self, mel):
            return None, {"hi": 0.7, "ta": 0.2, "en": 0.1}

        def transcribe(self, path, language, initial_prompt, fp16):
            used.update(language=language, fp16=fp16)
            return {"text": " லிஃப்ட் வேலை செய்யவில்லை "}

    fake = types.SimpleNamespace(load_model=lambda name: Engine(), load_audio=lambda path: [0.0],
                                 pad_or_trim=lambda audio: audio,
                                 log_mel_spectrogram=lambda audio, n_mels: types.SimpleNamespace(to=lambda d: d))
    monkeypatch.setitem(sys.modules, "whisper", fake)
    monkeypatch.setenv("TRANSCRIBE_BACKEND", "local")
    monkeypatch.setattr(voice, "_log", lambda *args, **kwargs: None)
    voice._whisper_model.cache_clear()
    assert voice.backend() == "local" and voice.model() == "whisper-small"
    assert voice.transcribe(b"OggS", "voice.ogg") == "லிஃப்ட் வேலை செய்யவில்லை"
    assert used == {"language": "ta", "fp16": False}
    voice._whisper_model.cache_clear()
    monkeypatch.setenv("TRANSCRIBE_BACKEND", "openai")
    assert voice.backend() == "openai"


def test_a_video_is_written_down_like_a_voice_note(bot, monkeypatch):
    sent, seen_by_ai = bot

    async def fake_download(file_id, max_bytes):
        return b"mp4"

    names = []

    def fake_transcribe(audio, name):
        names.append(name)
        return "Siling bilik air bocor"

    monkeypatch.setattr(handlers, "download_file", fake_download)
    monkeypatch.setattr(voice, "transcribe", fake_transcribe)
    video = {"message": {"chat": {"id": TG, "type": "private"}, "from": {"id": TG}, "caption": "Unit saya",
                         "video": {"file_id": "v", "duration": 20, "file_size": 4_000_000}}}
    asyncio.run(handlers.handle_update(video))
    assert names == ["video.mp4"] and seen_by_ai == ["Unit saya\nSiling bilik air bocor"]
    assert sent[0] == handlers.MESSAGES["video_received"]  # told at once that the video arrived
    with get_engine().connect() as conn:
        kind = conn.execute(text("SELECT c.input_kind FROM complaints c JOIN residents r ON r.id = c.resident_id "
                                 "WHERE r.telegram_user_id = :t"), {"t": TG}).scalar()
    assert kind == "video"


def test_a_reply_already_in_their_language_is_not_translated_again(monkeypatch):
    monkeypatch.setattr(translate, "translate_chat", lambda message_text, target: ("SHOULD NOT BE CALLED", None))
    assert translate.with_translation("你想订哪个时段？", "zh") == "你想订哪个时段？"
    assert translate.with_translation("Booking confirmed", "zh").endswith("🌐 SHOULD NOT BE CALLED")


def test_resident_registered_by_code_can_link_their_phone(bot, monkeypatch):
    """FR-47: someone who registered with an office code gets the Share button from /start and "link my phone"."""
    from app import residents

    sent, _ = bot
    buttons = []

    async def fake_keyboard(chat_id, message, keyboard):
        buttons.append(message)

    monkeypatch.setattr(handlers, "send_keyboard", fake_keyboard)
    email = "linkphone@test-languages.fixflow.test"
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM resident_profiles WHERE email = :e"), {"e": email})
        conn.execute(text(
            "INSERT INTO resident_profiles (unit_id, full_name, email, phone, occupant, email_verified_at) "
            "SELECT unit_id, 'Link Test', :e, :p, 'owner', now() FROM residents WHERE telegram_user_id = :t"),
            {"e": email, "p": residents.normalise_phone("+60 12-000 0241"), "t": TG})
    try:
        asyncio.run(handlers.handle_update(say("/start")))
        assert handlers.MESSAGES["share_phone"] in buttons[-1]  # already registered, so the button is offered
        asyncio.run(handlers.handle_update(say("link my phone")))
        assert buttons[-1] == handlers.MESSAGES["share_phone"]
        contact = {"message": {"chat": {"id": TG, "type": "private"}, "from": {"id": TG},
                               "contact": {"user_id": TG, "phone_number": "+60120000241"}}}
        asyncio.run(handlers.handle_update(contact))
        assert buttons[-1].startswith("Terima kasih, Link Test")
        asyncio.run(handlers.handle_update(say("link my phone")))
        assert sent[-1].startswith("Nombor telefon anda sudah disambung (Link Test")
    finally:
        with get_engine().begin() as conn:
            conn.execute(text("DELETE FROM audit_log WHERE action = 'registered_by_phone' AND actor_id IN "
                              "(SELECT id FROM residents WHERE telegram_user_id = :t)"), {"t": TG})
            conn.execute(text("DELETE FROM resident_profiles WHERE email = :e"), {"e": email})


def test_a_short_ai_outage_is_retried(monkeypatch):
    """OpenAI "server overloaded" (503) once in a while must not drop a booking chat: wait and try again."""
    import httpx
    import openai

    from app.ai import llm

    monkeypatch.setattr(llm, "RETRY_WAITS", (0, 0, 0))
    request = httpx.Request("POST", "https://api.openai.test/v1/chat/completions")
    tries = []

    def busy_twice():
        tries.append(1)
        if len(tries) < 3:
            raise openai.InternalServerError("overloaded", response=httpx.Response(503, request=request), body=None)
        return "answer"

    assert llm.with_retry(busy_twice) == "answer" and len(tries) == 3
    tries.clear()

    def bad_request():
        tries.append(1)
        raise openai.BadRequestError("bad", response=httpx.Response(400, request=request), body=None)

    with pytest.raises(openai.BadRequestError):
        llm.with_retry(bad_request)
    assert len(tries) == 1  # a real mistake is not retried


def test_a_speech_model_the_project_may_not_use_is_skipped(monkeypatch):
    """OpenAI projects do not all have every speech model: a refused one (403) is skipped, the next one is used."""
    import httpx
    import openai

    request = httpx.Request("POST", "https://api.openai.test/v1/audio/transcriptions")
    asked = []

    def create(model, file, prompt):
        asked.append(model)
        if model != "whisper-1":
            raise openai.PermissionDeniedError("no access", response=httpx.Response(403, request=request), body=None)
        return types.SimpleNamespace(text=" Siling bilik air bocor ")

    fake = types.SimpleNamespace(audio=types.SimpleNamespace(transcriptions=types.SimpleNamespace(create=create)))
    monkeypatch.setattr(voice, "_client", lambda: fake)
    monkeypatch.setattr(voice, "_log", lambda *args, **kwargs: None)
    monkeypatch.setattr(voice, "_working", [])
    monkeypatch.setenv("TRANSCRIBE_BACKEND", "openai")
    monkeypatch.delenv("TRANSCRIBE_MODEL", raising=False)
    assert voice.transcribe(b"OggS", "voice.ogg") == "Siling bilik air bocor"
    assert asked == ["gpt-transcribe", "gpt-4o-mini-transcribe", "whisper-1"]
    asked.clear()
    assert voice.transcribe(b"OggS", "voice.ogg") == "Siling bilik air bocor"
    assert asked == ["whisper-1"]  # remembered: the refused ones are not tried again


def test_sound_is_cleaned_before_it_is_written_down(monkeypatch):
    """FR-52: quiet voice / noisy place -> ffmpeg cleans the sound first; the original is the fallback."""
    import subprocess

    from app.ai import audio

    program = audio.ffmpeg()
    if program is None:
        pytest.skip("ffmpeg not installed (pip install imageio-ffmpeg)")
    quiet_tone = subprocess.run(  # 2 seconds of a very quiet tone, as an Opus voice note like Telegram's
        [program, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-af", "volume=0.02",
         "-c:a", "libopus", "-f", "ogg", "pipe:1"], capture_output=True, check=True).stdout
    cleaned = audio.clean(quiet_tone, "voice.ogg")
    assert cleaned is not None and cleaned[:4] == b"fLaC"  # 16 kHz mono FLAC, ready to send
    assert audio.clean(b"not a sound file", "voice.ogg") is None  # broken file: use the original
    monkeypatch.setenv("AUDIO_CLEANUP", "off")
    assert audio.clean(quiet_tone, "voice.ogg") is None
    monkeypatch.delenv("AUDIO_CLEANUP")

    heard = []

    def engine(sound, name):
        heard.append(name)
        return "" if name == "voice.flac" else "Paip bocor"  # nothing in the cleaned sound

    monkeypatch.setenv("TRANSCRIBE_BACKEND", "openai")
    monkeypatch.setattr(voice, "_openai", engine)
    monkeypatch.setattr(voice, "_log", lambda *args, **kwargs: None)
    assert voice.transcribe(quiet_tone, "voice.ogg") == "Paip bocor"
    assert heard == ["voice.flac", "voice.ogg"]  # cleaned first, then the original


def test_voice_and_video_files_are_kept_with_the_ticket_for_staff(bot, monkeypatch):
    """FR-52: the recording is saved in uploads/ with the ticket (staff play it); no ticket -> the file is removed."""
    from app.photos import UPLOAD_DIR, media_type
    from app.routers import complaints as complaints_router

    sent, _ = bot
    clip = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2000
    words = iter(["Siling bilik air bocor", "my tickets"])

    async def fake_download(file_id, max_bytes):
        return clip

    monkeypatch.setattr(handlers, "download_file", fake_download)
    monkeypatch.setattr(voice, "transcribe", lambda audio, name: next(words))
    before = set(UPLOAD_DIR.glob("*.mp4")) if UPLOAD_DIR.exists() else set()
    video = {"message": {"chat": {"id": TG, "type": "private"}, "from": {"id": TG},
                         "video": {"file_id": "v", "duration": 5, "file_size": len(clip)}}}
    asyncio.run(handlers.handle_update(video))
    with get_engine().connect() as conn:
        complaint_id, media = conn.execute(text(
            "SELECT c.id, c.media_path FROM complaints c JOIN residents r ON r.id = c.resident_id "
            "WHERE r.telegram_user_id = :t"), {"t": TG}).one()
    try:
        assert media and media.endswith(".mp4") and (UPLOAD_DIR / media).read_bytes() == clip
        staff = types.SimpleNamespace(role="staff", id=None)
        with get_engine().begin() as conn:
            served = complaints_router.get_media(complaint_id, conn, staff)
        assert served.media_type == "video/mp4" and served.path == UPLOAD_DIR / media

        asyncio.run(handlers.handle_update(video))  # says "my tickets": no new ticket, so the file is not kept
        now = set(UPLOAD_DIR.glob("*.mp4"))
        assert now - before == {UPLOAD_DIR / media}
    finally:
        (UPLOAD_DIR / media).unlink(missing_ok=True)
        with get_engine().begin() as conn:  # the test's own "staff viewed it" audit line
            conn.execute(text("DELETE FROM audit_log WHERE action = 'view_media' AND actor_id IS NULL AND target = :t"),
                         {"t": f"complaint:{complaint_id}"})
    assert media_type(b"OggS....", "voice") == "ogg" and media_type(b"MZ\x90\x00 not audio", "voice") is None
