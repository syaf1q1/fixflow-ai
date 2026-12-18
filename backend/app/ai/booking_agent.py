"""The AI booking assistant in Telegram (FR-48): "/book BBQ this Saturday evening for 15 people".

An agent with tools (OpenAI function calling). The AI understands the resident's words and talks with them; the CODE
decides everything that matters, through the tools:
  list_facilities   the facilities of the resident's own property, with hours, slot length, fee, deposit, most guests
  find_free_times   the free slots of one facility on one day (app/bookings.free_slots – the same rules as booking)
  make_booking      the request itself (app/bookings.request: hours, closures, double bookings, guests, slots)
  my_bookings / cancel_booking
  not_about_booking the message is something else (a complaint): the bot handles it as usual
The AI cannot book for another resident or property (the tools only know this resident), cannot skip a rule, and
cannot invent a free time: it only repeats what find_free_times returned. At most MAX_STEPS tool rounds per message.
The conversation is kept for SESSION_MINUTES in Redis, so the resident can answer "the 8 pm one, please".
Every call is logged in ai_runs (step "booking_agent"). Without the AI (no key, down) the resident gets the /book format.
"""

import json
import time as clock
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import redis
from openai import BadRequestError
from sqlalchemy import Connection, text

from app import bookings
from app.ai.llm import _client, _log, load_prompt, with_retry
from app.config import load_settings

MAX_STEPS = 6
SESSION_MINUTES = 15
MAX_HISTORY = 24  # messages kept for the next turn (the newest)

TOOLS = [
    {"type": "function", "function": {
        "name": "list_facilities", "description": "The facilities the resident can book, with rules and prices.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "find_free_times", "description": "Free slots of one facility on one date (Malaysia time).",
        "parameters": {"type": "object", "properties": {
            "facility_code": {"type": "string"}, "date": {"type": "string", "description": "YYYY-MM-DD"}},
            "required": ["facility_code", "date"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "make_booking", "description": "Ask for a booking. Only after the resident chose a free time.",
        "parameters": {"type": "object", "properties": {
            "facility_code": {"type": "string"}, "date": {"type": "string", "description": "YYYY-MM-DD"},
            "start_time": {"type": "string", "description": "HH:MM, a start time from find_free_times"},
            "slots": {"type": "integer", "description": "Slots in a row (1 unless the resident wants longer)"},
            "guests": {"type": "integer", "description": "Number of people, if the resident said"}},
            "required": ["facility_code", "date", "start_time"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "my_bookings", "description": "The resident's coming bookings.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "cancel_booking", "description": "Cancel one of the resident's own bookings (to cancel or reschedule).",
        "parameters": {"type": "object", "properties": {"booking_ref": {"type": "string", "description": "BK-000123"}},
                       "required": ["booking_ref"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "not_about_booking",
        "description": "The resident's message is not about booking (e.g. a complaint or a question about rules).",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
]

ChatFn = Callable[[list[dict[str, Any]], list[dict[str, Any]]], tuple[dict[str, Any], Any]]


def openai_chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> tuple[dict[str, Any], Any]:
    """One model call. Returns (assistant message as a dict, usage)."""
    model = load_settings().openai_model
    try:  # reasoning models only allow tools on chat completions with reasoning switched off
        response = with_retry(_client().chat.completions.create, model=model, messages=messages, tools=tools,
                              temperature=0, reasoning_effort="none")
    except BadRequestError as error:
        if "reasoning_effort" not in str(error):
            raise
        response = with_retry(_client().chat.completions.create, model=model, messages=messages, tools=tools,
                              temperature=0)
    message = response.choices[0].message
    out: dict[str, Any] = {"role": "assistant", "content": message.content or ""}
    if message.tool_calls:
        out["tool_calls"] = [{"id": c.id, "type": "function",
                              "function": {"name": c.function.name, "arguments": c.function.arguments}}
                             for c in message.tool_calls]
    return out, response.usage


# ---- the tools (only this resident, only their property) ----

def _day(value: str) -> date:
    return date.fromisoformat(value.strip())


def _tool(conn: Connection, resident: dict[str, Any], name: str, args: dict[str, Any], now: datetime) -> dict[str, Any]:
    property_id = bookings.resident_property(conn, resident)
    if name == "list_facilities":
        rows = conn.execute(text("SELECT * FROM facilities WHERE active AND property_id = :p ORDER BY name"),
                            {"p": property_id}).all()
        return {"facilities": [{
            "code": f.code, "name": f.name, "purpose": f.purpose, "hours": f"{f.opens_at:%H:%M}-{f.closes_at:%H:%M}",
            "slot_minutes": f.slot_minutes, "max_slots_in_a_row": f.max_slots, "bookings_per_slot": f.capacity,
            "max_people": f.max_guests or "no limit", "fee_rm_per_slot": float(f.fee_rm), "deposit_rm": float(f.deposit_rm),
            "needs_approval": f.needs_approval} for f in rows]}
    if name == "find_free_times":
        facility = bookings._facility(conn, str(args.get("facility_code", "")), property_id)
        if facility is None:
            return {"error": "No such facility. Use list_facilities for the codes."}
        day = _day(args["date"])
        return {"facility": facility.name, "date": day.isoformat(), "weekday": f"{day:%A}",
                "free": bookings.free_slots(conn, facility, day, now)}
    if name == "make_booking":
        hour, minute = (int(x) for x in str(args["start_time"]).split(":")[:2])
        booking_id, status = bookings.request(
            conn, resident, str(args["facility_code"]), _day(args["date"]), hour, minute, now,
            slots=int(args.get("slots") or 1), guests=args.get("guests"), source="agent")
        return {"booking_ref": bookings.ref(booking_id), "status": status, "done": True}
    if name == "my_bookings":
        return {"text": bookings.my_bookings(conn, resident)}
    if name == "cancel_booking":
        return {"text": bookings.cancel(conn, resident, f"/cancel {args.get('booking_ref', '')}")}
    return {"error": "Unknown tool."}


def run_tool(conn: Connection, resident: dict[str, Any], name: str, arguments: str, now: datetime) -> dict[str, Any]:
    """Wrong arguments or a broken rule come back to the AI as an error it must explain, never as a crash."""
    try:
        args = json.loads(arguments or "{}")
        if not isinstance(args, dict):
            raise ValueError
        return _tool(conn, resident, name, args, now)
    except bookings.BookingError as error:
        return {"error": str(error)}
    except (ValueError, KeyError, TypeError):
        return {"error": "Arguments not valid: dates are YYYY-MM-DD and times HH:MM."}


# ---- one turn of the conversation ----

def _system(now: datetime) -> dict[str, Any]:
    week = ", ".join(f"{now.date() + timedelta(days=i):%a %Y-%m-%d}" for i in range(8))
    return {"role": "system", "content": load_prompt("booking_agent").format(
        today=f"{now:%A %Y-%m-%d %H:%M}", week=week, max_days=bookings.MAX_DAYS_AHEAD)}


def converse(conn: Connection, resident: dict[str, Any], history: list[dict[str, Any]], resident_text: str,
             chat: ChatFn | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Returns {"reply": text, "history": [...], "finished": bool, "not_booking": bool, "booking_id": int | None}."""
    chat = chat or openai_chat
    now = now or datetime.now(bookings.MALAYSIA_TIME)
    messages = [_system(now), *history[-MAX_HISTORY:], {"role": "user", "content": resident_text[:1000]}]
    booking_id = None
    for _ in range(MAX_STEPS):
        started = clock.perf_counter()
        try:
            message, usage = chat(messages, TOOLS)
        except Exception:  # noqa: BLE001 - the AI is down or slow: the resident gets the command format instead
            _log("booking_agent", None, started, None, False)
            raise
        _log("booking_agent", None, started, usage, True)
        messages.append(message)
        calls = message.get("tool_calls") or []
        if not calls:
            break
        for call in calls:
            name = call["function"]["name"]
            if name == "not_about_booking":
                return {"reply": "", "history": [], "finished": True, "not_booking": True, "booking_id": None}
            result = run_tool(conn, resident, name, call["function"]["arguments"], now)
            if result.get("done"):
                booking_id = int(result["booking_ref"][3:])
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, default=str)})
    else:
        messages.append({"role": "assistant", "content": ""})
    if booking_id is not None:  # the card comes from the code, not from the AI's words
        return {"reply": bookings.booking_reply(conn, booking_id), "history": [], "finished": True,
                "not_booking": False, "booking_id": booking_id}
    reply = (messages[-1].get("content") or "").strip() or bookings.MESSAGES["usage"]
    # Only the words are kept for the next turn (no tool calls): the next turn asks the tools again, so a slot that was
    # taken in the meantime is never offered from memory.
    kept = [m for m in messages[1:] if m["role"] == "user" or (m["role"] == "assistant" and m.get("content")
                                                                and not m.get("tool_calls"))]
    return {"reply": reply, "history": kept, "finished": False, "not_booking": False, "booking_id": None}


# ---- the conversation between messages (Redis, 15 minutes) ----

def _redis() -> redis.Redis:
    return redis.Redis.from_url(load_settings().redis_url, socket_timeout=2, socket_connect_timeout=2)


def _key(telegram_user_id: int) -> str:
    return f"fixflow:booking_agent:{telegram_user_id}"


def load_session(telegram_user_id: int) -> list[dict[str, Any]] | None:
    try:
        raw = _redis().get(_key(telegram_user_id))
    except redis.RedisError:
        return None
    return json.loads(raw) if raw else None


def save_session(telegram_user_id: int, history: list[dict[str, Any]]) -> None:
    try:
        _redis().set(_key(telegram_user_id), json.dumps(history[-MAX_HISTORY:]), ex=SESSION_MINUTES * 60)
    except redis.RedisError:
        pass


def end_session(telegram_user_id: int) -> None:
    try:
        _redis().delete(_key(telegram_user_id))
    except redis.RedisError:
        pass
