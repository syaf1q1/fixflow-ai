"""Voice notes (FR-50, improvement guide item 12): the resident speaks, OpenAI writes it down, and the bot handles
the words exactly like a typed message (complaint, booking, "my tickets" ...). The audio is not kept.

The model is TRANSCRIBE_MODEL in .env (default gpt-4o-mini-transcribe). Every call is logged in ai_runs.
Note: audio cannot be masked like text (app/ai/masking.py), so names or numbers a resident SAYS reach the AI service.
"""

import os
import time

import openai

from app.ai.llm import _client, _log

MAX_SECONDS = 120              # longer voice notes are refused (cost, and a complaint fits in two minutes)
MAX_BYTES = 5 * 1024 * 1024
# Helps the model with local words; it is a hint, not an instruction.
HINT = ("A resident of a Malaysian condominium or housing estate, speaking English or Malay. Words: aduan, lif, blok, "
        "unit, tandas, paip bocor, tempah, dewan, BBQ, gelanggang, kolam, yuran, pengawal, JMB.")


def model() -> str:
    return os.getenv("TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")


def transcribe(audio: bytes, filename: str = "voice.ogg") -> str | None:
    """The spoken words, or None when the AI could not write them down (the resident is asked to type instead)."""
    started = time.perf_counter()
    try:
        result = _client().audio.transcriptions.create(model=model(), file=(filename, audio), prompt=HINT)
    except openai.OpenAIError:
        _log("transcribe", None, started, None, False, model=model())
        return None
    _log("transcribe", None, started, None, True, model=model())
    words = (getattr(result, "text", "") or "").strip()
    return words[:2000] or None
