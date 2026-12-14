from datetime import UTC, datetime, timedelta

from app.security.lockout import LOCK_MINUTES, MAX_FAILED_LOGINS, after_failed_login, is_locked

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def test_first_four_wrong_tries_only_count():
    failed = 0
    for expected in range(1, MAX_FAILED_LOGINS):
        failed, locked_until = after_failed_login(failed, NOW)
        assert failed == expected
        assert locked_until is None


def test_fifth_wrong_try_locks_for_15_minutes_and_resets_counter():
    failed, locked_until = after_failed_login(MAX_FAILED_LOGINS - 1, NOW)
    assert failed == 0
    assert locked_until == NOW + timedelta(minutes=LOCK_MINUTES)


def test_is_locked():
    assert is_locked(NOW + timedelta(minutes=1), NOW)
    assert not is_locked(NOW - timedelta(seconds=1), NOW)
    assert not is_locked(None, NOW)
