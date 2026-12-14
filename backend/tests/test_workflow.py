"""Day 3 step 3: the whole AI workflow (LangGraph) connected to the bot, with a FAKE AI.

Each test plays one kind of message through the real graph, routing rules, database and bot code.
Only the AI answers (classify, rule pick, draft) and Telegram are replaced. Uses the Docker database.
"""

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import ratelimit
from app.ai import graph, house_rules
from app.ai.checkpoint import postgres_saver, thread_config
from app.ai.schemas import Classification, Draft
from app.bot import handlers
from app.bot.handlers import GUARDHOUSE_PHONE, MESSAGES
from app.db import get_engine

RESIDENT = 900000051  # fake Telegram user id
UNIT = "B-16-01"
POOL_RULE = house_rules.RuleMatch("Rule 4.1", "The swimming pool is open from 7:00 am to 10:00 pm.", 0.3)


def sorted_as(complaint_type, urgency, location, request_type, route):
    return Classification(complaint_type=complaint_type, urgency=urgency, location=location,
                          request_type=request_type, suggested_route=route, reason="test")


class FakeAI:
    """Answers each AI step from a fixed script. classify=None means the AI is down."""

    def __init__(self, classify, rule=None, draft=True):
        self.classify, self.rule, self.draft = classify, rule, draft
        self.steps = []

    def call(self, step, prompt, schema, complaint_id=None):
        self.steps.append(step)
        if step == "classify":
            return self.classify
        if step == "draft" and self.draft:
            return Draft(reply_to_resident="The pool closes at 10 pm.", job_note_for_contractor="Check pool.")
        return None

    def pick(self, masked_text, complaint_id=None):
        self.steps.append("pick_rule")
        return self.rule


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"
    for complaint_id in conn.execute(text(mine), {"t": RESIDENT}).scalars():  # paused approvals
        postgres_saver().delete_thread(thread_config(complaint_id)["configurable"]["thread_id"])
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM audit_log WHERE target IN (SELECT 'complaint:' || id FROM ({mine}) x)"),
                 {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})


@pytest.fixture
def bot(monkeypatch):
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                              "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": RESIDENT, "u": UNIT})
    except OperationalError:
        pytest.skip("Database not running")
    ratelimit.reset(RESIDENT)
    sent = []

    async def fake_send(chat_id, message):
        sent.append(message)

    async def fake_typing(chat_id):
        pass

    monkeypatch.setattr(handlers, "send_message", fake_send)
    monkeypatch.setattr(handlers, "send_typing", fake_typing)

    def use(ai):
        monkeypatch.setattr(graph, "call_structured", ai.call)
        monkeypatch.setattr(graph, "pick_rule", ai.pick)
        return ai

    yield sent, use
    ratelimit.reset(RESIDENT)
    with get_engine().begin() as conn:
        clean(conn)


def send(message_text):
    update = {"message": {"chat": {"id": RESIDENT, "type": "private"}, "from": {"id": RESIDENT}, "text": message_text}}
    asyncio.run(handlers.handle_update(update))


def ticket():
    with get_engine().connect() as conn:
        row = conn.execute(text(
            "SELECT c.* FROM complaints c JOIN residents r ON r.id = c.resident_id "
            "WHERE r.telegram_user_id = :t ORDER BY c.id DESC LIMIT 1"), {"t": RESIDENT}).mappings().one()
        events = conn.execute(text("SELECT event FROM complaint_events WHERE complaint_id = :c ORDER BY id"),
                              {"c": row["id"]}).scalars().all()
    return row, events


def test_rule_question_gets_an_instant_answer_with_the_exact_rule(bot):
    sent, use = bot
    use(FakeAI(sorted_as("facilities", "low", "common_area", "ask_rule", "auto_reply"), rule=POOL_RULE))
    send("What time does the swimming pool close?")
    row, events = ticket()
    assert row["status"] == "auto_replied" and row["route"] == "auto_reply"
    assert row["rule_quoted"] == "Rule 4.1: The swimming pool is open from 7:00 am to 10:00 pm."
    assert row["closed_at"] is not None and row["sla_due_at"] is None
    assert events == ["created", "sorted", "routed", "auto_replied"]
    ticket_no = handlers.ticket_no(row["id"])
    assert sent == [f"The pool closes at 10 pm.\n\n📘 {row['rule_quoted']}\n\n"
                    + MESSAGES["auto_reply_footer"].format(ticket=ticket_no)]


def test_common_area_repair_becomes_a_staff_ticket(bot):
    sent, use = bot
    ai = use(FakeAI(sorted_as("electrical", "normal", "common_area", "report_problem", "staff")))
    send("Lampu koridor level 3 rosak")
    row, _ = ticket()
    assert row["status"] == "open" and row["route"] == "staff" and row["sla_due_at"] is not None
    assert row["job_note"] == "Check pool."  # draft is kept for staff, but not sent
    assert "pick_rule" not in ai.steps  # no house rule search for a common-area repair
    assert sent == [MESSAGES["received"].format(ticket=handlers.ticket_no(row["id"]))]


def test_ai_suggests_auto_reply_but_no_rule_is_found(bot):
    sent, use = bot
    use(FakeAI(sorted_as("other", "low", "own_unit", "ask_rule", "auto_reply"), rule=None))
    send("Boleh saya buat BBQ di balkoni?")
    row, _ = ticket()
    assert row["status"] == "open" and "auto_reply_blocked:no_rule_to_quote" in row["route_reasons"]
    assert sent == [MESSAGES["received"].format(ticket=handlers.ticket_no(row["id"]))]


def test_permission_request_waits_for_approval(bot):
    sent, use = bot
    use(FakeAI(sorted_as("renovation", "low", "own_unit", "request_permission", "approval"), rule=POOL_RULE))
    send("Boleh saya dapat kebenaran khas untuk renovate hari Ahad?")
    row, _ = ticket()
    assert row["status"] == "waiting_approval" and row["route"] == "approval"
    assert row["draft_reply"]  # staff will check this draft before anything is sent
    assert sent == [MESSAGES["received"].format(ticket=handlers.ticket_no(row["id"]))]


def test_emergency_is_answered_before_the_ai_and_only_once(bot):
    sent, use = bot
    use(FakeAI(sorted_as("lift", "high", "common_area", "report_problem", "staff")))  # AI under-rates it
    send("Someone is stuck in the lift at Block B, please help!")
    row, _ = ticket()
    assert row["urgency"] == "emergency" and row["route"] == "staff" and row["emergency_rules"] == ["lift_trapped"]
    assert sent == [MESSAGES["emergency"].format(ticket=handlers.ticket_no(row["id"]), phone=GUARDHOUSE_PHONE)]


def test_ai_down_still_saves_the_ticket_for_staff(bot):
    sent, use = bot
    ai = use(FakeAI(classify=None))
    send("Ada asap dan bau terbakar dari bilik suis tingkat 5")
    row, _ = ticket()
    assert row["status"] == "not_sorted" and row["route_reasons"] == ["ai_not_sorted"]
    assert row["urgency"] == "emergency"  # the code rules still work without the AI
    assert ai.steps == ["classify"]  # no draft when the AI could not sort it
    assert len(sent) == 1 and "KECEMASAN" in sent[0]


def test_no_draft_means_no_auto_reply(bot):
    sent, use = bot
    use(FakeAI(sorted_as("facilities", "low", "common_area", "ask_rule", "auto_reply"), rule=POOL_RULE, draft=False))
    send("What time does the swimming pool close?")
    row, _ = ticket()
    assert row["status"] == "open" and "auto_reply_blocked:no_draft" in row["route_reasons"]


def test_workflow_crash_still_reaches_staff(bot, monkeypatch):
    sent, _ = bot

    def crash(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr("app.ai.workflow.run_graph", crash)
    send("Paip bocor di tandas")
    row, _ = ticket()
    assert row["status"] == "not_sorted" and "workflow_error" in row["route_reasons"]
    assert sent == [MESSAGES["received"].format(ticket=handlers.ticket_no(row["id"]))]


def test_auto_replied_ticket_can_still_go_to_staff(bot):
    sent, use = bot
    use(FakeAI(sorted_as("facilities", "low", "common_area", "ask_rule", "auto_reply"), rule=POOL_RULE))
    send("What time does the swimming pool close?")
    row, _ = ticket()
    send(f"/staff {handlers.ticket_no(row['id'])}")
    row, _ = ticket()
    assert row["status"] == "open" and row["closed_at"] is None and row["sla_due_at"] is not None
