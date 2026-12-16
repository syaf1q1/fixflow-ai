"""Optional Langfuse tracing of the AI workflow (NFR-10). Off unless LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set.

One complaint = one trace named after its ticket (FF-000123), grouped by session = the ticket. Inside it:
every AI call (classify, pick_rule, same_problem, draft) as a "generation" with the prompt, the answer, tokens,
cost and time, and the embedding calls. The trace's output is what CODE decided (type, urgency, route and the
route reasons), so the AI's suggestion and the final decision can be compared side by side.

Privacy: the prompts already contain only the MASKED complaint text (app/ai/masking.py), the same text OpenAI
gets. No Telegram ids, names or phone numbers are added. ai_runs in our own database stays the record of
every call; Langfuse is an extra view for debugging and for the demo.

Safety: tracing never changes what the workflow does. If the langfuse package is missing, the keys are empty, or
Langfuse is down, every function here does nothing and the complaint is handled exactly as before.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from functools import lru_cache
from typing import Any

import app.config  # noqa: F401 - loads .env before the LANGFUSE_* values are read

DEFAULT_BASE_URL = "http://localhost:3100"  # the local Langfuse moved off port 3000 (see langfuse/README.md)


def enabled() -> bool:
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")) and _client() is not None


@lru_cache
def _client() -> Any:
    """The Langfuse client, or None when tracing is off or the package is not installed."""
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    try:
        from langfuse import Langfuse
    except ImportError:
        print("Langfuse keys are set but the langfuse package is not installed: tracing is off.")
        return None
    try:
        return Langfuse(
            public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
            secret_key=os.environ["LANGFUSE_SECRET_KEY"],
            base_url=os.getenv("LANGFUSE_BASE_URL") or DEFAULT_BASE_URL,
            environment=os.getenv("LANGFUSE_ENVIRONMENT") or "development",
        )
    except Exception as error:  # noqa: BLE001 - tracing must never stop the app
        print(f"Langfuse could not start ({type(error).__name__}): tracing is off.")
        return None


class _Observation:
    """What `generation()` yields. `done()` records the answer; without Langfuse it does nothing."""

    def __init__(self, span: Any = None) -> None:
        self._span = span

    def done(self, output: Any = None, usage: Any = None, cost_usd: float | None = None, ok: bool = True,
             error: str | None = None) -> None:
        if self._span is None:
            return
        try:
            details: dict[str, Any] = {"output": output}
            tokens = {"input": getattr(usage, "prompt_tokens", None), "output": getattr(usage, "completion_tokens", None)}
            tokens = {k: v for k, v in tokens.items() if isinstance(v, int)}
            if tokens:
                details["usage_details"] = tokens
            if cost_usd is not None:
                details["cost_details"] = {"total": cost_usd}
            if not ok:
                details["level"] = "ERROR"
                details["status_message"] = error or "No valid answer"
            self._span.update(**details)
        except Exception:  # noqa: BLE001, S110 - tracing must never stop the app
            pass


@contextmanager
def _safe(manager: Any) -> Iterator[Any]:
    """Enters a Langfuse context manager; if Langfuse fails, carries on without it."""
    try:
        span = manager.__enter__()
    except Exception:  # noqa: BLE001
        yield None
        return
    try:
        yield span
    finally:
        try:
            manager.__exit__(None, None, None)
        except Exception:  # noqa: BLE001, S110
            pass


@contextmanager
def generation(step: str, model: str, prompt: Any, as_type: str = "generation") -> Iterator[_Observation]:
    """One AI call. Use: `with generation("classify", model, messages) as call: ... call.done(answer, usage)`."""
    client = _client()
    if client is None:
        yield _Observation()
        return
    try:
        manager = client.start_as_current_observation(name=step, as_type=as_type, model=model, input=prompt)
    except Exception:  # noqa: BLE001
        yield _Observation()
        return
    with _safe(manager) as span:
        yield _Observation(span)


@contextmanager
def trace(name: str, ticket: str | None = None, tags: list[str] | None = None) -> Iterator[_Observation]:
    """The root of one trace (one complaint, one renovation summary or one evaluation case).
    `done(output)` records what the code decided. Spans opened inside it become its children."""
    client = _client()
    if client is None:
        yield _Observation()
        return
    try:
        manager = client.start_as_current_observation(name=name, as_type="chain")
        attributes = _attributes(name, ticket, tags or [])
    except Exception:  # noqa: BLE001
        yield _Observation()
        return
    with _safe(manager) as span, _safe(attributes):
        yield _Observation(span)


def _attributes(name: str, ticket: str | None, tags: list[str]) -> Any:
    """Trace name, session (= the ticket, so a reopened ticket's runs sit together) and tags for every span inside."""
    try:
        from langfuse import propagate_attributes
    except ImportError:
        return nullcontext()
    return propagate_attributes(trace_name=name, session_id=ticket, tags=tags)


def flush() -> None:
    """Sends what is waiting (call at shutdown and at the end of scripts such as the evaluation)."""
    client = _client()
    if client is not None:
        try:
            client.flush()
        except Exception:  # noqa: BLE001, S110
            pass
