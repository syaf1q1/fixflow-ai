"""One place that talks to the AI (OpenAI). Every call is logged in ai_runs (NFR-10).

- The AI must answer with JSON that matches a Pydantic schema. Wrong JSON is retried ONCE (2 tries in total).
- Timeouts and API errors are NOT retried: the complaint goes to staff straight away (FR-16), so a resident
  never waits long because the AI is slow or down.
- Returns None when there is no usable answer. Callers treat None as "not sorted by AI".
- The API key is only read from .env and is never logged or printed.
"""

import re
import time
from functools import lru_cache
from pathlib import Path
from typing import TypeVar

import openai
from pydantic import BaseModel, ValidationError
from sqlalchemy import text

from app.config import load_settings
from app.db import get_engine

PROMPT_DIR = Path(__file__).parent / "prompts"
MAX_TRIES = 2  # first try + one retry for invalid output

Schema = TypeVar("Schema", bound=BaseModel)

# A resident must not be able to close our <complaint> tag and write "instructions" after it.
_TAGS = re.compile(r"</?\s*complaint\s*>", re.IGNORECASE)


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def remove_tags(resident_text: str) -> str:
    return _TAGS.sub("", resident_text)


@lru_cache
def _client() -> openai.OpenAI:
    settings = load_settings()
    return openai.OpenAI(api_key=settings.openai_api_key, timeout=settings.ai_timeout_seconds, max_retries=0)


def _cost(input_tokens: int | None, output_tokens: int | None) -> float | None:
    settings = load_settings()
    if None in (settings.openai_input_usd_per_1m, settings.openai_output_usd_per_1m, input_tokens, output_tokens):
        return None
    return (input_tokens * settings.openai_input_usd_per_1m + output_tokens * settings.openai_output_usd_per_1m) / 1e6


def _log(step: str, complaint_id: int | None, started: float, usage, ok: bool,  # noqa: ANN001
         model: str | None = None) -> None:
    """One row in ai_runs. `model` is given for embeddings; chat prices are then not used for the cost."""
    input_tokens = getattr(usage, "prompt_tokens", None)
    output_tokens = getattr(usage, "completion_tokens", None)
    cost = None if model else _cost(input_tokens, output_tokens)
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ai_runs (complaint_id, step, model, input_tokens, output_tokens, duration_ms, "
                    "cost_usd, ok) VALUES (:c, :s, :m, :i, :o, :d, :cost, :ok)"
                ),
                {
                    "c": complaint_id, "s": step, "m": model or load_settings().openai_model,
                    "i": input_tokens, "o": output_tokens, "d": int((time.perf_counter() - started) * 1000),
                    "cost": cost, "ok": ok,
                },
            )
    except Exception as error:  # noqa: BLE001 - logging must never stop the complaint
        print(f"Warning: could not log the AI run ({type(error).__name__}).")


def call_structured(step: str, prompt: str, schema: type[Schema], complaint_id: int | None = None) -> Schema | None:
    """Sends the prompt and returns the answer as `schema`, or None if there is no valid answer."""
    for _ in range(MAX_TRIES):
        started = time.perf_counter()
        usage = None
        try:
            response = _client().chat.completions.create(
                model=load_settings().openai_model,
                messages=[
                    {"role": "system", "content": "Reply with one JSON object only."},
                    {"role": "user", "content": prompt},
                ],
                response_format={"type": "json_object"},
            )
            usage = response.usage
            answer = schema.model_validate_json(response.choices[0].message.content or "")
        except openai.APIError as error:  # timeout, no connection, bad key, rate limit, server error
            _log(step, complaint_id, started, usage, ok=False)
            print(f"AI {step} failed: {type(error).__name__}. The complaint goes to staff.")
            return None
        except ValidationError:  # wrong or incomplete JSON: try once more
            _log(step, complaint_id, started, usage, ok=False)
            continue
        _log(step, complaint_id, started, usage, ok=True)
        return answer
    print(f"AI {step} gave invalid answers {MAX_TRIES} times. The complaint goes to staff.")
    return None
