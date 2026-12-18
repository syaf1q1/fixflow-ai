"""Voice notes and videos (FR-50, FR-52; improvement guide item 12): the resident speaks (or films and talks), the
words are written down, and the bot handles them exactly like a typed message (complaint, booking, "my tickets" ...).
The audio and video are not kept.

Two engines, chosen with TRANSCRIBE_BACKEND in .env:
- "openai" (default): OpenAI with the same OPENAI_API_KEY; model TRANSCRIBE_MODEL (default gpt-4o-mini-transcribe).
  Accepts Telegram's .ogg voice notes and .mp4 videos directly.
- "local": Whisper (https://github.com/openai/whisper) on this computer, nothing leaves it. Model WHISPER_MODEL
  (default "small"; "medium" is better for Tamil but slower). Needs `pip install openai-whisper` and ffmpeg.
  The language is limited to Malay, English, Mandarin and Tamil (Whisper would otherwise guess among 99).
Every call is logged in ai_runs (step "transcribe").
Note: audio cannot be masked like text (app/ai/masking.py); with "openai", what a resident SAYS reaches OpenAI.
"""

import os
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import openai

from app.ai.audio import clean
from app.ai.llm import _client, _log, with_retry

MAX_SECONDS = 120              # longer voice notes and videos are refused (cost, and a complaint fits in two minutes)
MAX_BYTES = 20 * 1024 * 1024   # Telegram lets a bot download 20 MB at most
LANGUAGES = ("ms", "en", "zh", "ta")  # Whisper's codes: Malay, English, Mandarin (Chinese), Tamil
# Helps the model with local words; it is a hint, not an instruction.
HINT = ("A resident of a Malaysian condominium or housing estate, speaking Malay, English, Mandarin or Tamil. Words: "
        "aduan, lif, blok, unit, tandas, paip bocor, tempah, dewan, BBQ, gelanggang, kolam, yuran, pengawal, JMB.")


def backend() -> str:
    return "local" if os.getenv("TRANSCRIBE_BACKEND", "openai").strip().lower() == "local" else "openai"


# OpenAI speech models, best first. Not every OpenAI project may use every model: the ones it may not are skipped.
OPENAI_MODELS = ("gpt-transcribe", "gpt-4o-mini-transcribe", "whisper-1")
_working: list[str] = []  # the model that worked last, so the next note does not try the refused ones again


def _candidates() -> list[str]:
    chosen = os.getenv("TRANSCRIBE_MODEL", "").strip()
    order = [*_working, *([chosen] if chosen else []), *OPENAI_MODELS]
    return list(dict.fromkeys(order))


def model() -> str:
    if backend() == "local":
        return "whisper-" + os.getenv("WHISPER_MODEL", "small")
    return _candidates()[0]


def _openai(audio: bytes, filename: str) -> str:
    refused: openai.OpenAIError | None = None
    for name in _candidates():
        try:
            result = with_retry(_client().audio.transcriptions.create, model=name, file=(filename, audio), prompt=HINT)
        except (openai.PermissionDeniedError, openai.NotFoundError) as error:  # this project may not use that model
            refused = error
            continue
        _working[:] = [name]
        return getattr(result, "text", "") or ""
    raise refused or openai.OpenAIError("No speech model is available.")


@lru_cache(maxsize=1)
def _whisper_model() -> Any:
    import whisper  # noqa: PLC0415 - optional: only needed for TRANSCRIBE_BACKEND=local

    return whisper.load_model(os.getenv("WHISPER_MODEL", "small"))


def best_language(probabilities: dict[str, float]) -> str:
    """The most likely of Malay, English, Mandarin and Tamil (never one of Whisper's other 95 languages)."""
    return max(LANGUAGES, key=lambda code: probabilities.get(code, 0.0))


def _local(audio: bytes, filename: str) -> str:
    import whisper  # noqa: PLC0415

    suffix = Path(filename).suffix or ".ogg"
    with tempfile.TemporaryDirectory() as folder:  # Whisper (ffmpeg) reads a file; removed straight after
        path = Path(folder) / f"note{suffix}"
        path.write_bytes(audio)
        engine = _whisper_model()
        sample = whisper.pad_or_trim(whisper.load_audio(str(path)))
        mel = whisper.log_mel_spectrogram(sample, n_mels=engine.dims.n_mels).to(engine.device)
        _, probabilities = engine.detect_language(mel)
        result = engine.transcribe(str(path), language=best_language(probabilities), initial_prompt=HINT,
                                   fp16=str(engine.device) != "cpu")
    return result.get("text", "")


def transcribe(audio: bytes, filename: str = "voice.ogg") -> str | None:
    """The spoken words, or None when they could not be written down (the resident is asked to type instead)."""
    started = time.perf_counter()
    engine = _local if backend() == "local" else _openai
    cleaned = clean(audio, filename)  # quiet voice and background noise (app/ai/audio.py)
    tries = [(cleaned, "voice.flac"), (audio, filename)] if cleaned else [(audio, filename)]
    words = ""
    try:
        for sound, name in tries:  # the cleaned sound first; the original if that gave no words
            words = (engine(sound, name) or "").strip()
            if words.strip(" .…"):
                break
    except (openai.OpenAIError, ImportError, RuntimeError, OSError) as error:
        print(f"Warning: transcription failed ({type(error).__name__}).")
        _log("transcribe", None, started, None, False, model=model())
        return None
    _log("transcribe", None, started, None, True, model=model())
    return words.strip()[:2000] or None
