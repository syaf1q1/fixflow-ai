"""Day 3 step 2: house rules search (RAG), with FAKE embeddings (no key, no cost).

The fake turns text into numbers by counting words, so texts that share words are "close". The real
OpenAI model understands meaning (and Malay); that is checked live with app.ai.try_rules.
Everything runs inside a database transaction that is rolled back, so the real house_rule_chunks is untouched.
"""

import hashlib
import math
import re
from types import SimpleNamespace

import httpx
import openai
import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.ai import graph, house_rules
from app.db import get_engine


def fake_vector(words: str) -> list[float]:
    vector = [0.0] * house_rules.DIMENSIONS
    for word in re.findall(r"[a-z]+", words.lower()):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % house_rules.DIMENSIONS] += 1.0
    length = math.sqrt(sum(n * n for n in vector)) or 1.0
    return [n / length for n in vector]


class FakeEmbeddings:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0
        self.embeddings = SimpleNamespace(create=self._create)

    def _create(self, model, input, dimensions):  # noqa: A002 - same name as the OpenAI SDK
        self.calls += 1
        if self.fail:
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com"))
        return SimpleNamespace(
            data=[SimpleNamespace(embedding=fake_vector(t)) for t in input],
            usage=SimpleNamespace(prompt_tokens=10 * len(input)),
        )


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(house_rules, "_log", lambda *args, **kwargs: None)  # do not write ai_runs rows in tests
    monkeypatch.setattr(house_rules, "_client", lambda: FakeEmbeddings())
    try:
        connection = get_engine().connect()
    except OperationalError:
        pytest.skip("Database not running")
    transaction = connection.begin()
    house_rules.load_house_rules(connection, house_rules.RULES_FILE.read_text(encoding="utf-8"))
    yield connection
    transaction.rollback()
    connection.close()


def test_every_rule_in_the_file_is_split_out():
    markdown = house_rules.RULES_FILE.read_text(encoding="utf-8")
    rules = house_rules.split_rules(markdown)
    assert len(rules) == markdown.count("\n- **Rule ")
    refs = [ref for ref, _, _ in rules]
    assert len(set(refs)) == len(refs)  # no rule twice
    rule_73 = dict((ref, body) for ref, _, body in rules)["Rule 7.3"]
    assert rule_73.endswith("the management repairs it.")  # lines that continue the rule are joined


def test_rules_are_stored_with_1536_numbers(conn):
    count, size = conn.execute(text("SELECT count(*), max(vector_dims(embedding)) FROM house_rule_chunks")).one()
    assert count == 32 and size == house_rules.DIMENSIONS


def test_a_close_question_puts_the_right_rule_first(conn):
    matches = house_rules.nearest_rules(conn, fake_vector("What are the swimming pool opening hours for children"))
    assert matches[0].rule_ref == "Rule 4.1"
    assert len(matches) <= house_rules.TOP_K
    assert [m.distance for m in matches] == sorted(m.distance for m in matches)


def test_an_unrelated_question_finds_nothing(conn):
    assert house_rules.nearest_rules(conn, fake_vector("barbecue grill satay")) == []


def test_ai_down_means_not_found(monkeypatch):
    monkeypatch.setattr(house_rules, "_log", lambda *args, **kwargs: None)
    monkeypatch.setattr(house_rules, "_client", lambda: FakeEmbeddings(fail=True))
    assert house_rules.search_rules("swimming pool hours") == []
    assert house_rules.pick_rule("swimming pool hours") is None


POOL = house_rules.RuleMatch("Rule 4.1", "The swimming pool is open from 7:00 am to 10:00 pm.", 0.3)
GYM = house_rules.RuleMatch("Rule 4.3", "The gym is open from 6:00 am to 11:00 pm.", 0.5)


@pytest.mark.parametrize("ai_choice, expected", [
    ({"rule_ref": "Rule 4.1", "reason": "pool hours"}, POOL),
    ({"rule_ref": " Rule 4.3 ", "reason": "gym"}, GYM),          # spaces around it are fine
    ({"rule_ref": None, "reason": "no rule fits"}, None),
    ({"rule_ref": "Rule 99.9", "reason": "invented"}, None),     # not one of the candidates -> refused
    (None, None),                                                # AI down or invalid twice
])
def test_the_ai_can_only_choose_from_the_rules_found(monkeypatch, ai_choice, expected):
    monkeypatch.setattr(house_rules, "search_rules", lambda text_in, complaint_id=None: [POOL, GYM])
    sent = {}

    def fake_call(step, prompt, schema, complaint_id=None):
        sent["prompt"] = prompt
        return schema.model_validate(ai_choice) if ai_choice else None

    monkeypatch.setattr(house_rules, "call_structured", fake_call)
    assert house_rules.pick_rule("Bila kolam renang tutup?") == expected
    assert "Rule 4.1: The swimming pool" in sent["prompt"] and "Bila kolam renang tutup?" in sent["prompt"]


def test_no_candidates_means_no_ai_call(monkeypatch):
    monkeypatch.setattr(house_rules, "search_rules", lambda text_in, complaint_id=None: [])
    monkeypatch.setattr(house_rules, "call_structured", lambda *a, **k: pytest.fail("AI should not be called"))
    assert house_rules.pick_rule("bbq on balcony") is None


def test_graph_node_quotes_the_rule_or_nothing(monkeypatch):
    found = house_rules.RuleMatch("Rule 2.1", "Quiet hours are from 11:00 pm to 7:00 am.", 0.2)
    monkeypatch.setattr(graph, "pick_rule", lambda text_in, complaint_id=None: found)
    assert graph.house_rules_node({"masked_text": "noise at night"}) == {
        "rule_quoted": "Rule 2.1: Quiet hours are from 11:00 pm to 7:00 am."
    }
    monkeypatch.setattr(graph, "pick_rule", lambda text_in, complaint_id=None: None)
    assert graph.house_rules_node({"masked_text": "bbq"}) == {"rule_quoted": None}
