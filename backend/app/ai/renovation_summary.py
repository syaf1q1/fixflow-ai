"""AI summary of a /renovate application for staff (FR-26). Design: docs/WORKFLOWS.md 4.2, step 3.

Code already checked the dates and workers (app/renovation.py). The AI only summarises and points at the
renovation rules; it never approves. Rule numbers are checked against our own rule list, so a made-up rule is dropped.
Written once, when staff first open the application; if the AI fails, staff simply see no summary.
"""

from sqlalchemy import text

from app.ai import tracing
from app.ai.llm import call_structured, load_prompt, remove_tags
from app.ai.schemas import RenovationSummary
from app.db import get_engine

STEP = "renovation_summary"


def renovation_rules() -> dict[str, str]:
    """Rules 1.x (Renovation) from the house rules loaded on Day 3: {"Rule 1.1": "Renovation work is allowed ..."}."""
    with get_engine().begin() as conn:
        rows = conn.execute(
            text("SELECT rule_ref, text FROM house_rule_chunks WHERE rule_ref LIKE 'Rule 1.%' ORDER BY rule_ref")
        ).all()
    return {ref: body for ref, body in rows}


def format_summary(answer: RenovationSummary, known_rules: set[str]) -> str:
    """The stored text: the summary, the rules (only real ones) and the points to check."""
    lines = [answer.summary.strip()]
    rules = [ref for ref in dict.fromkeys(answer.rules_that_apply) if ref in known_rules]
    if rules:
        lines.append("Rules: " + ", ".join(rules))
    lines += [f"Check: {concern.strip()}" for concern in answer.concerns[:5] if concern.strip()]
    return "\n".join(lines)


def summarise(application_id: int) -> str | None:
    """Writes the summary if there is none yet. Returns the summary (old or new), or None if the AI failed."""
    with get_engine().begin() as conn:
        row = conn.execute(
            text("SELECT a.work_description, a.contractor_company, a.workers, a.start_date, a.end_date, a.ai_summary, "
                 "u.unit_no FROM renovation_applications a JOIN units u ON u.id = a.unit_id WHERE a.id = :id"),
            {"id": application_id},
        ).mappings().first()
    if row is None:
        return None
    if row["ai_summary"]:
        return row["ai_summary"]
    rules = renovation_rules()
    prompt = load_prompt("summarise_renovation").format(
        rules="\n".join(f"{ref}: {body}" for ref, body in rules.items()),
        unit=row["unit_no"],
        work=remove_tags(row["work_description"]),
        contractor=remove_tags(row["contractor_company"]),
        start=f"{row['start_date']:%d/%m/%Y}",
        end=f"{row['end_date']:%d/%m/%Y}",
        days=(row["end_date"] - row["start_date"]).days + 1,
        workers=row["workers"],
    )
    with tracing.trace(f"Renovation {application_id}", tags=["renovation"]):
        answer = call_structured(STEP, prompt, RenovationSummary)
    if answer is None:
        return None
    summary = format_summary(answer, set(rules))
    with get_engine().begin() as conn:  # only the first summary is kept
        conn.execute(
            text("UPDATE renovation_applications SET ai_summary = :s WHERE id = :id AND ai_summary IS NULL"),
            {"s": summary, "id": application_id},
        )
    return summary
