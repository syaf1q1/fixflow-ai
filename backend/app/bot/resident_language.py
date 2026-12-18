"""FR-51 for staff updates: a message from the office (reply, contractor assigned, work started or done, closed,
renovation decision, overdue notice) gets the same Mandarin or Tamil copy that the bot's own replies get, for a
resident whose last message was in that language. Malay/English stays first, so staff always know what was sent.
A failed translation just sends the Malay/English message (translate.with_translation returns it unchanged)."""

import asyncio

from sqlalchemy import text

from app.ai import translate
from app.db import get_engine

# The language of their last message; if that was Malay/English (for example "/status"), the language of their latest
# ticket, so a resident who reported in Mandarin still gets the Mandarin copy of the office's updates.
LANGUAGE = ("SELECT COALESCE(r.language, (SELECT c.language FROM complaints c WHERE c.resident_id = r.id "
            "AND c.language IS NOT NULL ORDER BY c.id DESC LIMIT 1)) "
            "FROM residents r WHERE r.telegram_chat_id = :c AND r.left_at IS NULL ORDER BY r.id DESC LIMIT 1")


def _language(chat_id: int) -> str | None:
    with get_engine().connect() as conn:
        return conn.execute(text(LANGUAGE), {"c": chat_id}).scalar()


async def for_resident(chat_id: int | None, message: str) -> str:
    """The message to send to this chat: unchanged, or with the resident's Mandarin/Tamil copy added."""
    if chat_id is None or not message:
        return message
    language = await asyncio.to_thread(_language, chat_id)
    if language not in ("zh", "ta"):
        return message
    return await asyncio.to_thread(translate.with_translation, message, language)
