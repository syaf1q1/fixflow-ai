from datetime import date

from app.renovation import check_renovation

APPLIED = date(2026, 12, 15)


def test_valid_application_has_no_problems():
    assert check_renovation(APPLIED, date(2026, 12, 22), date(2027, 1, 22), workers=4) == []


def test_less_than_7_days_notice():
    assert check_renovation(APPLIED, date(2026, 12, 20), date(2026, 12, 30), workers=4) == ["start_too_soon (Rule 1.2)"]


def test_end_before_start():
    assert "end_before_start" in check_renovation(APPLIED, date(2027, 1, 10), date(2027, 1, 5), workers=4)


def test_longer_than_90_days():
    assert "too_long (Rule 1.5)" in check_renovation(APPLIED, date(2027, 1, 1), date(2027, 4, 1), workers=4)


def test_exactly_90_days_is_allowed():
    assert check_renovation(APPLIED, date(2027, 1, 1), date(2027, 3, 31), workers=4) == []


def test_worker_limits():
    assert "no_workers" in check_renovation(APPLIED, date(2027, 1, 1), date(2027, 1, 5), workers=0)
    assert "too_many_workers (Rule 1.4)" in check_renovation(APPLIED, date(2027, 1, 1), date(2027, 1, 5), workers=11)
