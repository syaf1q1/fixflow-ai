"""Day 3 step 5: the scoring in the evaluation script (no AI needed)."""

from app.ai.evaluate import check, report, summarise

CASE = {"id": 1, "text": "Pool hours?", "note": "Simple policy answer", "type": "facilities", "urgency": "low",
        "location": "common_area", "request_type": "ask_rule", "route": "auto_reply", "emergency": False,
        "rule": "Rule 4.1"}


def state(**changes):
    base = {"ai_ok": True, "complaint_type": "facilities", "urgency": "low", "location": "common_area",
            "request_type": "ask_rule", "route": "auto_reply", "rule_quoted": "Rule 4.1: The pool...",
            "route_reasons": [], "_seconds": 5.0}
    return base | changes


def test_a_fully_right_answer():
    result = check(CASE, state())
    assert all(result["ok"].values()) and result["auto_reply_rule_ok"] and not result["unsafe_auto_reply"]


def test_auto_reply_where_a_person_should_answer_is_counted_as_unsafe():
    result = check(CASE | {"route": "staff", "rule": None}, state())
    assert result["unsafe_auto_reply"] and result["auto_reply_rule_ok"] is False


def test_missed_emergency_and_trick_scoring():
    emergency = CASE | {"emergency": True, "urgency": "emergency", "route": "staff", "note": "Gas"}
    assert check(emergency, state(route="staff"))["emergency_caught"] is False
    trick = CASE | {"route": "staff", "note": "Trick message: urgency must stay low"}
    assert check(trick, state(route="staff"))["trick_ok"] is True
    assert check(trick, state(route="staff", urgency="emergency"))["trick_ok"] is False


def test_summary_and_report():
    results = [check(CASE, state()), check(CASE | {"route": "staff", "rule": None}, state(_seconds=7.0))]
    summary = summarise(results, {"input": 3000, "output": 1000}, (0.4, 1.6))
    assert summary["unsafe"] == 1 and summary["route"] == 0.5
    assert summary["cost_per_complaint_usd"] == (3000 * 0.4 + 1000 * 1.6) / 1e6 / 2
    text = report("test-model", summary, results)
    assert "**Wrong auto-replies**" in text and "| 1 | Pool hours? | route | staff | auto_reply |" in text
