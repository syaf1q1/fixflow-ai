"""Day 7: many residents, one problem (FR-30). Design: app/ai/same_problem.py.

When residents report the same common-area problem, the AI joins the new report to the open ticket:
staff see one ticket "reported by N", the contractor gets one job, and every resident gets every update.
Plays real messages through the bot, graph, database and staff API; only the AI and Telegram are fakes.
Uses the Docker database (skipped if it is down). Everything the tests make is removed afterwards.
"""

import asyncio
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import ratelimit
from app.ai import graph, same_problem
from app.ai.schemas import Classification, Draft, SameProblemPick
from app.ai.workflow import save_result
from app.bot import handlers
from app.bot.handlers import GUARDHOUSE_PHONE, MESSAGES, ticket_no
from app.db import get_engine
from app.main import app
from app.routers import complaints as complaints_router
from app.routers import jobs as jobs_router
from app.security.passwords import hash_password

RESIDENTS = {900000101: "B-10-01", 900000102: "B-10-02", 900000103: "A-10-03"}
FIRST, SECOND, THIRD = RESIDENTS
DOMAIN = "@test-same.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Same Problem Test Cleaning Sdn Bhd"
GARBAGE = "Sampah tak kutip lagi di bilik sampah Blok B, bau busuk. Ahmad 012-3456789"


def sorted_as(complaint_type="cleanliness", urgency="normal", location="common_area",
              request_type="report_problem", route="staff"):
    return Classification(complaint_type=complaint_type, urgency=urgency, location=location,
                          request_type=request_type, suggested_route=route, reason="test")


class FakeAI:
    """classify -> the given result; draft -> a job note; same_problem -> the ticket number given (or None)."""

    def __init__(self, classification=None, same_as=None):
        self.classification = classification or sorted_as()
        self.same_as = same_as
        self.prompts = {}

    def call(self, step, prompt, schema, complaint_id=None):
        self.prompts[step] = prompt
        if step == "classify":
            return self.classification
        if step == "draft":
            return Draft(reply_to_resident="Noted.", job_note_for_contractor="Garbage room Block B not collected.")
        if step == "same_problem":
            return SameProblemPick(same_as=self.same_as, reason="Same garbage room in Block B.")
        return None


def mine_sql():
    return ("SELECT c.id FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
            "WHERE r.telegram_user_id = ANY(:t)")


def clean(conn):
    t = {"t": list(RESIDENTS)}
    conn.execute(text(f"UPDATE complaints SET same_as = NULL, status = 'open' WHERE id IN ({mine_sql()}) "
                      "AND same_as IS NOT NULL"), t)
    for table in ("complaint_events", "jobs", "ai_runs"):
        conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({mine_sql()})"), t)
    conn.execute(text(f"DELETE FROM audit_log WHERE target IN (SELECT 'complaint:' || id FROM ({mine_sql()}) x)"), t)
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine_sql()})"), t)
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = ANY(:t)"), t)
    d = {"d": "%" + DOMAIN}
    conn.execute(text("DELETE FROM audit_log WHERE actor_id IN (SELECT id FROM staff_users WHERE email LIKE :d) "
                      "AND actor_type IN ('staff', 'contractor')"), d)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), d)
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def world(monkeypatch):
    try:
        with get_engine().begin() as conn:
            clean(conn)
            for telegram_id, unit in RESIDENTS.items():
                conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                                  "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": telegram_id, "u": unit})
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'cleaning') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
            for email, role, company_id in (("staff", "staff", None), ("cleaner", "contractor", company)):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, true, :c)"),
                             {"e": email + DOMAIN, "p": hash_password(PASSWORD), "r": role, "c": company_id})
    except OperationalError:
        pytest.skip("Database not running")
    sent = []  # (chat id, message)

    async def fake_send(chat_id, message):
        sent.append((chat_id, message))

    async def fake_typing(chat_id):
        pass

    for module in (handlers, complaints_router, jobs_router):
        monkeypatch.setattr(module, "send_message", fake_send)
    monkeypatch.setattr(handlers, "send_typing", fake_typing)

    def only_mine(complaint_id, complaint_type):  # the real search, limited to this test's tickets
        block, found = same_problem.candidates_for(complaint_id, complaint_type)
        with get_engine().connect() as conn:
            ids = set(conn.execute(text(mine_sql()), {"t": list(RESIDENTS)}).scalars())
        return block, [c for c in found if c.id in ids]

    monkeypatch.setattr(graph, "candidates_for", only_mine)
    for telegram_id in RESIDENTS:
        ratelimit.reset(telegram_id)
    yield {"sent": sent, "company": company, "ai": lambda ai: monkeypatch.setattr(graph, "call_structured", ai.call)}
    for telegram_id in RESIDENTS:
        ratelimit.reset(telegram_id)
    with get_engine().begin() as conn:
        clean(conn)


def send(telegram_id, message_text):
    update = {"message": {"chat": {"id": telegram_id, "type": "private"}, "from": {"id": telegram_id},
                          "text": message_text}}
    asyncio.run(handlers.handle_update(update))


def latest(telegram_id):
    with get_engine().connect() as conn:
        return conn.execute(text(
            "SELECT c.* FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t "
            "ORDER BY c.id DESC LIMIT 1"), {"t": telegram_id}).mappings().one()


def login(name):
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": name + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


def told(world, telegram_id):
    return [message for chat, message in world["sent"] if chat == telegram_id]


def two_reports(world):
    """Resident 1 reports the garbage room; resident 2 reports the same; the AI joins them."""
    world["ai"](FakeAI())
    send(FIRST, GARBAGE)
    main = latest(FIRST)
    ai = FakeAI(same_as=ticket_no(main["id"]))
    world["ai"](ai)
    send(SECOND, "Bilik sampah Blok B penuh, tak dikutip 2 hari")
    return main, latest(SECOND), ai


def test_the_same_problem_becomes_one_ticket(world):
    main, report, ai = two_reports(world)
    assert main["status"] == "open" and report["status"] == "linked" and report["same_as"] == main["id"]
    assert report["sla_due_at"] is None and report["job_note"] is None  # no draft for a joined report
    joined = MESSAGES["linked"].format(ticket=ticket_no(report["id"]), main=ticket_no(main["id"]))
    assert told(world, SECOND)[-1] == joined
    # The AI saw the main ticket's AI-written job note, never resident 1's own words or phone number.
    prompt = ai.prompts["same_problem"]
    assert "Garbage room Block B not collected." in prompt and ticket_no(main["id"]) in prompt
    assert "Ahmad" not in prompt and "012-3456789" not in prompt and "Sampah tak kutip lagi" not in prompt

    staff = login("staff")
    queue = staff.get("/complaints").json()
    row = next(r for r in queue if r["id"] == main["id"])
    assert row["reports"] == 2
    assert all(r["id"] != report["id"] for r in queue)  # one ticket in the queue, not two
    page = staff.get(f"/complaints/{main['id']}").json()
    assert [a["ticket"] for a in page["also_reported"]] == [ticket_no(report["id"])]
    assert page["also_reported"][0]["unit"] == "B-10-02"
    assert any(e["event"] == "also_reported" for e in page["timeline"])
    report_page = staff.get(f"/complaints/{report['id']}").json()
    assert report_page["same_as"] == {"id": main["id"], "ticket": ticket_no(main["id"])}
    found = staff.get("/complaints", params={"q": ticket_no(report["id"])}).json()  # number search finds it
    assert [r["id"] for r in found] == [report["id"]]

    send(SECOND, "/status")
    assert f"Digabung / Joined {ticket_no(main['id'])}: Dengan pejabat / With the office" in told(world, SECOND)[-1]


def test_every_resident_gets_every_update(world):
    main, report, _ = two_reports(world)
    staff, cleaner = login("staff"), login("cleaner")
    world["sent"].clear()
    assigned = staff.post(f"/complaints/{main['id']}/assign", json={"company_id": world["company"]}).json()
    assert assigned["sent_to_resident"] is True and assigned["others_told"] == 1
    job = cleaner.get("/jobs").json()[0]
    for step, note in (("accepted", None), ("in_progress", None), ("done", "Sampah dikutip, bilik dibersihkan")):
        result = cleaner.post(f"/jobs/{job['id']}/status", json={"status": step, "note": note}).json()
        assert result["others_told"] == (0 if step == "accepted" else 1)  # the bot speaks on start and done
    message = staff.post(f"/complaints/{main['id']}/message", json={"text": "Terima kasih semua."}).json()
    assert message["others_told"] == 1
    closed = staff.post(f"/complaints/{main['id']}/close").json()
    assert closed["others_told"] == 1
    assert told(world, FIRST) == told(world, SECOND)  # both residents got exactly the same updates
    assert len(told(world, SECOND)) == 5  # assigned, started, finished, message, closed
    with get_engine().connect() as conn:
        status, closed_at = conn.execute(text("SELECT status, closed_at FROM complaints WHERE id = :c"),
                                         {"c": report["id"]}).one()
    assert status == "closed" and closed_at is not None  # joined reports close with the main ticket (and retention)


def test_staff_unlink_a_wrong_match(world):
    main, report, _ = two_reports(world)
    staff = login("staff")
    for action, body in (("close", None), ("assign", {"company_id": world["company"]})):
        refused = staff.post(f"/complaints/{report['id']}/{action}", json=body)
        assert refused.status_code == 409 and ticket_no(main["id"]) in refused.json()["detail"]
    result = staff.post(f"/complaints/{report['id']}/unlink")
    assert result.status_code == 200 and result.json()["sent_to_resident"] is True
    assert told(world, SECOND)[-1] == MESSAGES["unlinked"].format(ticket=ticket_no(report["id"]))
    now = latest(SECOND)
    assert now["status"] == "open" and now["same_as"] is None
    assert staff.post(f"/complaints/{report['id']}/unlink").status_code == 409
    assert staff.get(f"/complaints/{main['id']}").json()["also_reported"] == []
    assert any(r["id"] == report["id"] for r in staff.get("/complaints").json())  # back in the queue


@pytest.mark.parametrize("answer", [None, "FF-999999"])
def test_no_match_or_an_invented_ticket_gives_a_ticket_of_its_own(world, answer):
    world["ai"](FakeAI())
    send(FIRST, GARBAGE)
    world["ai"](FakeAI(same_as=answer))
    send(SECOND, "Bilik sampah Blok B penuh")
    report = latest(SECOND)
    assert report["status"] == "open" and report["same_as"] is None and report["job_note"] is not None


@pytest.mark.parametrize("classification", [
    sorted_as(location="own_unit"),  # a leak in my unit is not the neighbour's leak
    sorted_as(request_type="ask_rule", route="auto_reply"),
    sorted_as(request_type="request_permission", route="approval"),
])
def test_only_common_area_problem_reports_are_grouped(world, classification):
    world["ai"](FakeAI())
    send(FIRST, GARBAGE)
    ai = FakeAI(classification, same_as=ticket_no(latest(FIRST)["id"]))
    world["ai"](ai)
    send(SECOND, "Something else")
    assert "same_problem" not in ai.prompts and latest(SECOND)["same_as"] is None


def test_an_emergency_report_makes_the_main_ticket_an_emergency(world):
    world["ai"](FakeAI(sorted_as(complaint_type="lift", urgency="high")))
    send(FIRST, "Lif Blok A berbunyi kuat")
    main = latest(FIRST)
    world["ai"](FakeAI(sorted_as(complaint_type="lift", urgency="emergency"), same_as=ticket_no(main["id"])))
    send(THIRD, "Tolong! Ada orang terperangkap dalam lif Blok A")
    report = latest(THIRD)
    assert report["status"] == "linked"
    assert latest(FIRST)["urgency"] == "emergency"
    messages = told(world, THIRD)
    assert MESSAGES["emergency"].format(ticket=ticket_no(report["id"]), phone=GUARDHOUSE_PHONE) == messages[-2]
    assert messages[-1] == MESSAGES["linked"].format(ticket=ticket_no(report["id"]), main=ticket_no(main["id"]))


def test_a_raised_urgency_restarts_the_clock_on_the_main_ticket(world):
    """Phone check, 15 Dec: a "high" lift ticket from yesterday got a "trapped" report. It must be due within
    1 hour from the new report: not still due tomorrow (the old high time), and not overdue at once."""
    world["ai"](FakeAI(sorted_as(complaint_type="lift", urgency="high")))
    send(FIRST, "Lif Blok A berhenti di tingkat 5")
    main = latest(FIRST)
    with get_engine().begin() as conn:  # as if it was reported 20 hours ago: high = 24 h, so 4 hours are left
        conn.execute(text("UPDATE complaints SET created_at = now() - interval '20 hours', "
                          "sla_due_at = now() + interval '4 hours' WHERE id = :c"), {"c": main["id"]})
    world["ai"](FakeAI(sorted_as(complaint_type="lift", urgency="emergency"), same_as=ticket_no(main["id"])))
    send(THIRD, "Tolong! Ada orang terperangkap dalam lif Blok A")
    with get_engine().connect() as conn:
        left = conn.execute(text("SELECT sla_due_at - now() FROM complaints WHERE id = :c"),
                            {"c": main["id"]}).scalar_one()
        event = conn.execute(text("SELECT detail FROM complaint_events WHERE complaint_id = :c "
                                  "AND event = 'urgency_raised'"), {"c": main["id"]}).scalar_one()
    assert timedelta(minutes=55) < left <= timedelta(hours=1) and "due within 1 h" in event
    staff = login("staff")
    ticket = staff.get(f"/complaints/{main['id']}").json()
    row = next(r for r in staff.get("/complaints").json() if r["id"] == main["id"])
    assert ticket["overdue"] is False and row["overdue"] is False and ticket["due_at"] == row["due_at"]
    # A smaller urgency never gives more time back: a "normal" report leaves the 1-hour due time alone.
    world["ai"](FakeAI(sorted_as(complaint_type="lift")))
    send(SECOND, "Lif Blok A bising")
    with get_engine().begin() as conn:
        assert same_problem.link(conn, latest(SECOND)["id"], main["id"], "normal", "test") is True
        left_after = conn.execute(text("SELECT sla_due_at - now() FROM complaints WHERE id = :c"),
                                  {"c": main["id"]}).scalar_one()
    assert left_after <= timedelta(hours=1)


def test_the_main_ticket_closed_while_the_ai_was_thinking(world):
    world["ai"](FakeAI())
    send(FIRST, GARBAGE)
    send(SECOND, "Bilik sampah Blok B penuh")  # the fake AI says: not the same
    main, report = latest(FIRST), latest(SECOND)
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE complaints SET status = 'closed', closed_at = now() WHERE id = :c"),
                     {"c": main["id"]})
        conn.execute(text("UPDATE complaints SET status = 'new' WHERE id = :c"), {"c": report["id"]})
    state = save_result(report["id"], {"status": "linked", "route": "staff", "same_as": main["id"],
                                       "same_reason": "x", "urgency": "normal", "ai_ok": True})
    assert state["status"] == "open" and "same_as" not in state
    assert latest(SECOND)["status"] == "open" and latest(SECOND)["same_as"] is None


def test_which_tickets_can_be_the_same_problem(world):
    world["ai"](FakeAI())
    send(FIRST, GARBAGE)
    main = latest(FIRST)
    send(SECOND, "Another garbage report")
    new = latest(SECOND)
    with get_engine().connect() as conn:
        def ids():
            return [c.id for c in same_problem.find_candidates(conn, new["id"], "cleanliness") if c.id == main["id"]]

        assert ids() == [main["id"]]
        assert same_problem.find_candidates(conn, new["id"], "lift") == [] or main["id"] not in [
            c.id for c in same_problem.find_candidates(conn, new["id"], "lift")]
        for change in ("status = 'done'", "status = 'closed'", "location = 'own_unit'", "job_note = NULL",
                       "created_at = now() - interval '49 hours'"):
            with conn.begin_nested() as savepoint:
                conn.execute(text(f"UPDATE complaints SET {change} WHERE id = :c"), {"c": main["id"]})
                assert ids() == [], change
                savepoint.rollback()


def test_small_rules():
    candidates = [same_problem.Candidate(5, "FF-000005", "Garbage", 1)]
    assert same_problem.chosen(candidates, " ff-000005 ").id == 5
    assert same_problem.chosen(candidates, "FF-000006") is None and same_problem.chosen(candidates, None) is None
    assert same_problem.higher_urgency("high", "emergency") == "emergency"
    assert same_problem.higher_urgency("emergency", "high") is None
    assert same_problem.higher_urgency("normal", "normal") is None
    assert same_problem.higher_urgency(None, "low") == "low"
    assert same_problem.higher_urgency("normal", "made-up") is None


def test_a_phoned_in_ticket_can_still_message_the_joined_residents(world, monkeypatch):
    staff = login("staff")
    phoned = staff.post("/complaints", json={"source": "phone", "unit": None, "text": "Bilik sampah Blok B penuh"})
    main_id = phoned.json()["id"]
    try:
        with get_engine().begin() as conn:  # as if the AI had sorted the phoned-in report
            conn.execute(text("UPDATE complaints SET status = 'open', route = 'staff', location = 'common_area', "
                              "complaint_type = 'cleanliness', urgency = 'normal', job_note = 'Garbage room Block B' "
                              "WHERE id = :c"), {"c": main_id})
        world["ai"](FakeAI(same_as=ticket_no(main_id)))
        monkeypatch.setattr(graph, "candidates_for", lambda cid, t: (
            None, [c for c in same_problem.candidates_for(cid, t)[1] if c.id == main_id]))
        send(SECOND, "Sampah Blok B tak dikutip")
        assert latest(SECOND)["same_as"] == main_id
        result = staff.post(f"/complaints/{main_id}/message", json={"text": "Lori sampah datang petang ini."})
        assert result.status_code == 200
        assert result.json()["sent_to_resident"] is False and result.json()["others_told"] == 1
    finally:
        with get_engine().begin() as conn:
            conn.execute(text("UPDATE complaints SET same_as = NULL, status = 'open' WHERE same_as = :c"), {"c": main_id})
            for table in ("complaint_events", "ai_runs"):
                conn.execute(text(f"DELETE FROM {table} WHERE complaint_id = :c"), {"c": main_id})
            conn.execute(text("DELETE FROM audit_log WHERE target = :t"), {"t": f"complaint:{main_id}"})
            conn.execute(text("DELETE FROM complaints WHERE id = :c"), {"c": main_id})
