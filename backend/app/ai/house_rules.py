"""House rules search (RAG) with pgvector (FR-08).

1. load_house_rules() splits data/house_rules.md into one piece per "Rule x.y", turns each piece into numbers
   with the OpenAI embedding model, and stores them in house_rule_chunks. Run it again whenever the rules change.
2. search_rules() turns the (masked) complaint into numbers the same way and returns the TOP_K closest rules.
3. pick_rule() lets the AI choose the one candidate that really answers the message, or none.
   The code then checks the choice is one of the candidates and uses the rule text from OUR database,
   so the AI can never invent or change a rule. No rule -> the bot says "not found in the house rules"
   and the office answers.

Why not just "closest rule wins"? Measured on eval/test_complaints.jsonl with the real model: the closest rule
was right 13 of 18 times, and distances of right and wrong matches overlap (0.31-0.81 vs 0.54-0.80), so no
single cut-off works. The right rule was in the top 5 for 17 of 18.
"""

import re
import time
from dataclasses import dataclass
from pathlib import Path

import openai
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.ai import tracing
from app.ai.llm import _client, _log, call_structured, load_prompt
from app.ai.schemas import RulePick
from app.config import load_settings
from app.db import get_engine

RULES_FILE = Path(__file__).resolve().parents[3] / "data" / "house_rules.md"
DIMENSIONS = 1536  # must match house_rule_chunks.embedding vector(1536)
TOP_K = 5  # candidates given to the AI to choose from
# Cosine distance: 0 = same meaning, 1 = unrelated. Candidates further away than this are dropped.
MAX_DISTANCE = 0.85

_RULE = re.compile(r"^- \*\*(Rule \d+\.\d+)\*\*\s*(.*)$")


@dataclass(frozen=True)
class RuleMatch:
    rule_ref: str
    text: str
    distance: float


def split_rules(markdown: str) -> list[tuple[str, str, str]]:
    """Returns (rule_ref, section, rule_text) for every "- **Rule x.y** ..." line and its indented next lines."""
    rules: list[list[str]] = []
    section = ""
    for line in markdown.splitlines():
        if line.startswith("## "):
            section = re.sub(r"^\d+\.\s*", "", line[3:].strip())
            continue
        found = _RULE.match(line)
        if found:
            rules.append([found.group(1), section, found.group(2).strip()])
        elif rules and line.startswith("  ") and line.strip():
            rules[-1][2] += " " + line.strip()  # the rule continues on the next line
        elif not line.strip() or line.startswith("#"):
            continue
    return [(ref, sec, body) for ref, sec, body in rules]


def _vector(numbers: list[float]) -> str:
    return "[" + ",".join(f"{n:.7f}" for n in numbers) + "]"  # pgvector's text form


def embed(texts: list[str], complaint_id: int | None = None) -> list[list[float]] | None:
    """Text -> numbers with the OpenAI embedding model. None if the AI is down (the caller then says "not found")."""
    model = load_settings().openai_embedding_model
    started = time.perf_counter()
    with tracing.generation("embed", model, texts, as_type="embedding") as call:
        try:
            response = _client().embeddings.create(model=model, input=texts, dimensions=DIMENSIONS)
        except openai.APIError as error:
            _log("embed", complaint_id, started, None, ok=False, model=model)
            call.done(ok=False, error=type(error).__name__)
            print(f"AI embed failed: {type(error).__name__}.")
            return None
        _log("embed", complaint_id, started, response.usage, ok=True, model=model)
        call.done(output=f"{len(response.data)} vectors of {DIMENSIONS} numbers", usage=response.usage)
    return [item.embedding for item in response.data]


def load_house_rules(conn: Connection, markdown: str) -> int:
    """Replaces all stored rules with the ones in `markdown`. Returns how many were stored."""
    rules = split_rules(markdown)
    # The section name is added so "Rule 2.1 Quiet hours..." is also found by a question about "noise".
    vectors = embed([f"{section}: {ref} {body}" for ref, section, body in rules])
    if vectors is None:
        raise RuntimeError("Could not reach the AI to read the house rules. Check OPENAI_API_KEY.")
    conn.execute(text("DELETE FROM house_rule_chunks"))
    for (ref, _section, body), vector in zip(rules, vectors, strict=True):
        conn.execute(
            text("INSERT INTO house_rule_chunks (rule_ref, text, embedding) VALUES (:r, :t, CAST(:v AS vector))"),
            {"r": ref, "t": body, "v": _vector(vector)},
        )
    return len(rules)


def nearest_rules(conn: Connection, vector: list[float]) -> list[RuleMatch]:
    rows = conn.execute(
        text(
            "SELECT rule_ref, text, embedding <=> CAST(:v AS vector) AS distance FROM house_rule_chunks "
            "ORDER BY distance LIMIT :k"
        ),
        {"v": _vector(vector), "k": TOP_K},
    ).all()
    return [RuleMatch(r.rule_ref, r.text, float(r.distance)) for r in rows if r.distance <= MAX_DISTANCE]


def search_rules(masked_text: str, complaint_id: int | None = None) -> list[RuleMatch]:
    """Up to TOP_K house rules close to the complaint, closest first. Empty if none, or if the AI is down."""
    vectors = embed([masked_text], complaint_id)
    if vectors is None:
        return []
    with get_engine().connect() as conn:
        return nearest_rules(conn, vectors[0])


def pick_rule(masked_text: str, complaint_id: int | None = None) -> RuleMatch | None:
    """The one house rule that answers the complaint, or None ("not found in the house rules")."""
    candidates = search_rules(masked_text, complaint_id)
    if not candidates:
        return None
    rules = "\n".join(f"- {c.rule_ref}: {c.text}" for c in candidates)
    prompt = load_prompt("pick_rule").replace("{rules}", rules).replace("{complaint}", masked_text)
    choice = call_structured("pick_rule", prompt, RulePick, complaint_id)
    if choice is None:
        return None
    by_ref = {c.rule_ref: c for c in candidates}
    return by_ref.get((choice.rule_ref or "").strip())  # anything not in the list (an invented rule) -> None


def main() -> None:
    """python -m app.ai.house_rules  -> loads data/house_rules.md into the database."""
    with get_engine().begin() as conn:
        count = load_house_rules(conn, RULES_FILE.read_text(encoding="utf-8"))
    print(f"Loaded {count} house rules into house_rule_chunks.")


if __name__ == "__main__":
    main()
