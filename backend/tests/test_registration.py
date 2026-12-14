"""FR-01: /start registration with a unit number and a one-time code. Uses the Docker database (skipped if down)."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.bot.handlers import MESSAGES, parse_registration, reply_for
from app.db import get_engine
from app.ratelimit import reset
from app.security.codes import hash_code

UNIT = "B-20-05"
CODE = "TEST-CODE"  # made only for this test; the real codes are in data/registration_codes.local.csv
USER_A, USER_B = 900000001, 900000002  # fake Telegram user ids


def test_parse_registration_accepts_common_ways_of_typing():
    assert parse_registration("A-12-03 K7QM-3XPA") == ("A-12-03", "K7QM3XPA")
    assert parse_registration("  a-12-3 k7qm3xpa ") == ("A-12-03", "k7qm3xpa")
    assert parse_registration("A-12-03 K7QM 3XPA") == ("A-12-03", "K7QM3XPA")
    assert parse_registration("A-12-03,PN5J-BHXQ") == ("A-12-03", "PN5JBHXQ")
    assert parse_registration("my lift is broken") is None
    assert parse_registration("A-12-03") is None


@pytest.fixture
def conn():
    
    try:
        engine = get_engine()
        with engine.connect() as check:
            check.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("Database not running")

    def clean(c):
        reset(USER_A)
        reset(USER_B)
        c.execute(text("DELETE FROM residents WHERE telegram_user_id IN (:a, :b)"), {"a": USER_A, "b": USER_B})
        c.execute(text("DELETE FROM registration_codes WHERE code_hash = :h"), {"h": hash_code(CODE)})

    with engine.begin() as c:
        clean(c)
        unit_id = c.execute(text("SELECT id FROM units WHERE unit_no = :u"), {"u": UNIT}).scalar_one()
        c.execute(
            text("INSERT INTO registration_codes (unit_id, code_hash, expires_at) "
                 "VALUES (:u, :h, now() + interval '1 day')"),
            {"u": unit_id, "h": hash_code(CODE)},
        )
    with engine.begin() as c:
        yield c
    with engine.begin() as c:
        clean(c)


def test_unregistered_user_is_asked_to_register(conn):
    assert reply_for(conn, USER_A, USER_A, "/start") == MESSAGES["welcome"]
    assert reply_for(conn, USER_A, USER_A, "my lift is broken") == MESSAGES["not_registered"]


def test_wrong_code_or_unit_is_refused(conn):
    assert reply_for(conn, USER_A, USER_A, f"{UNIT} AAAA-AAAA") == MESSAGES["wrong_code"]
    assert reply_for(conn, USER_A, USER_A, "A-01-01 TEST-CODE") == MESSAGES["wrong_code"]  # code of another unit
    assert reply_for(conn, USER_A, USER_A, "Z-99-99 TEST-CODE") == MESSAGES["wrong_code"]  # no such unit


def test_right_code_registers_once_only(conn):
    assert reply_for(conn, USER_A, USER_A, f"{UNIT} test-code") == MESSAGES["registered"].format(unit=UNIT)
    assert reply_for(conn, USER_A, USER_A, "/start") == MESSAGES["already_registered"].format(unit=UNIT)
    # The same code cannot register a second Telegram account.
    assert reply_for(conn, USER_B, USER_B, f"{UNIT} TEST-CODE") == MESSAGES["wrong_code"]