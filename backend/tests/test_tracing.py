"""NFR-10: optional Langfuse tracing (app/ai/tracing.py), with a FAKE Langfuse client and a FAKE OpenAI.

Checks: tracing is off without keys (and without the package); every AI call becomes a generation with the
masked prompt, the answer, tokens and cost; failed calls are marked as errors; a complaint becomes one trace
named after its ticket whose output is what code decided (no complaint text); and a broken Langfuse never changes
what the workflow does. Uses the Docker database for ai_runs (skipped if it is down).
"""

import sys
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import openai
import pytest

from app.ai import llm, tracing, workflow
from tests.test_ai_classify import GOOD, classify, runs, use_fake  # noqa: F401 - runs is a fixture


class FakeLangfuse:
    """Records every observation: its settings, its parent and every update."""

    def __init__(self, fail_on_start=False, fail_on_update=False):
        self.observations = []
        self.stack = []
        self.fail_on_start = fail_on_start
        self.fail_on_update = fail_on_update
        self.flushed = False

    def start_as_current_observation(self, **settings):
        if self.fail_on_start:
            raise RuntimeError("Langfuse is down")
        record = {**settings, "parent": self.stack[-1]["name"] if self.stack else None, "updates": []}
        self.observations.append(record)

        @contextmanager
        def manager():
            self.stack.append(record)
            try:
                yield SimpleNamespace(update=lambda **details: self._update(record, details))
            finally:
                self.stack.pop()
        return manager()

    def _update(self, record, details):
        if self.fail_on_update:
            raise RuntimeError("Langfuse is down")
        record["updates"].append(details)

    def flush(self):
        self.flushed = True


@pytest.fixture
def langfuse(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "_client", lambda: fake)
    return fake


@pytest.fixture
def clean_cache():
    tracing._client.cache_clear()
    yield
    tracing._client.cache_clear()


# ---------- on / off ----------

def test_off_without_keys(monkeypatch, clean_cache):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert not tracing.enabled()
    with tracing.trace("FF-000001", ticket="FF-000001") as run, tracing.generation("classify", "m", "p") as call:
        call.done(output={"a": 1})
        run.done(output={"route": "staff"})
    tracing.flush()  # does nothing


def test_off_when_the_package_is_missing(monkeypatch, clean_cache):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setitem(sys.modules, "langfuse", None)  # "import langfuse" now fails
    assert not tracing.enabled()


# ---------- what is recorded ----------

def test_an_ai_call_becomes_a_generation_with_the_masked_prompt(monkeypatch, runs, langfuse):
    monkeypatch.setattr(llm, "_cost", lambda i, o: 0.0001)
    use_fake(monkeypatch, [GOOD])
    assert classify("Lift B rosak. Call me 012-3456789")["ai_ok"] is True
    (call,) = langfuse.observations
    assert call["name"] == "classify" and call["as_type"] == "generation"
    sent = call["input"][-1]["content"]
    assert "Lift B rosak" in sent and "012-3456789" not in sent  # the same masked text OpenAI got
    (update,) = call["updates"]
    assert update["output"]["complaint_type"] == "lift"
    assert update["usage_details"] == {"input": 400, "output": 50} and update["cost_details"] == {"total": 0.0001}
    assert "level" not in update


def test_failed_calls_are_marked_as_errors(monkeypatch, runs, langfuse):
    timeout = openai.APITimeoutError(request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))
    use_fake(monkeypatch, ["not json", timeout])
    assert classify("Lift B rosak")["ai_ok"] is False
    first, second = langfuse.observations
    assert first["updates"][0]["level"] == "ERROR" and first["updates"][0]["status_message"] == "Invalid JSON"
    assert first["updates"][0]["output"] == "not json"
    assert second["updates"][0] == {"output": None, "level": "ERROR", "status_message": "APITimeoutError"}


def test_a_complaint_is_one_trace_with_what_code_decided(monkeypatch, langfuse):
    decided = {"ai_ok": True, "complaint_type": "lift", "urgency": "emergency", "ai_urgency": "high",
               "emergency_rules_matched": ["trapped"], "route": "staff", "route_reasons": ["emergency"],
               "status": "open", "original_text": "Saya Ali, 012-3456789, terperangkap", "masked_text": "x",
               "draft_reply": "y"}
    groups = []
    monkeypatch.setattr(tracing, "_attributes", lambda name, ticket, tags: groups.append((name, ticket, tags))
                        or tracing.nullcontext())

    def fake_graph(complaint_id, text_in):
        with tracing.generation("classify", "m", "masked prompt") as call:  # an AI step inside the workflow
            call.done(output={"complaint_type": "lift"})
        return decided

    monkeypatch.setattr(workflow, "run_graph", fake_graph)
    monkeypatch.setattr(workflow, "save_result", lambda complaint_id, state: state)
    assert workflow.process_complaint(123, "Saya Ali, 012-3456789, terperangkap") == decided
    root, step = langfuse.observations
    assert root["name"] == "FF-000123" and root["as_type"] == "chain" and root["parent"] is None
    assert step["parent"] == "FF-000123"
    assert groups == [("FF-000123", "FF-000123", ["complaint", "telegram"])]
    output = root["updates"][0]["output"]
    assert output["route"] == "staff" and output["emergency_rules_matched"] == ["trapped"]
    assert not {"original_text", "masked_text", "draft_reply"} & set(output)  # no complaint text in the trace


# ---------- a broken Langfuse changes nothing ----------

@pytest.mark.parametrize("broken", [FakeLangfuse(fail_on_start=True), FakeLangfuse(fail_on_update=True)])
def test_a_broken_langfuse_never_stops_the_ai(monkeypatch, runs, broken):
    monkeypatch.setattr(tracing, "_client", lambda: broken)
    use_fake(monkeypatch, [GOOD])
    assert classify("Lift B rosak")["complaint_type"] == "lift"
    assert [row.ok for row in runs()] == [True]  # still logged in our own ai_runs
    tracing.flush()
