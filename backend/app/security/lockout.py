"""Lock an account after too many wrong passwords (NFR-02: 5 tries, then 15 minutes)."""

from datetime import datetime, timedelta

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15


def is_locked(locked_until: datetime | None, now: datetime) -> bool:
    return locked_until is not None and locked_until > now


def after_failed_login(failed_logins: int, now: datetime) -> tuple[int, datetime | None]:
    """Returns the new (failed_logins, locked_until).

    On the 5th wrong try the account locks and the counter starts again from 0,
    so after the 15 minutes the user has 5 fresh tries.
    """
    failed = failed_logins + 1
    if failed >= MAX_FAILED_LOGINS:
        return 0, now + timedelta(minutes=LOCK_MINUTES)
    return failed, None
