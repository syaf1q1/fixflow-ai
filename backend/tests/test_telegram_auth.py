from app.security.telegram_auth import is_valid_telegram_secret


def test_correct_secret_is_accepted() -> None:
    assert is_valid_telegram_secret("s3cret-value", "s3cret-value")


def test_wrong_or_missing_secret_is_rejected() -> None:
    assert not is_valid_telegram_secret("wrong", "s3cret-value")
    assert not is_valid_telegram_secret(None, "s3cret-value")
    assert not is_valid_telegram_secret("", "s3cret-value")


def test_empty_expected_secret_never_matches() -> None:
    # If the server is misconfigured with no secret, reject everything instead of accepting everything.
    assert not is_valid_telegram_secret("", "")
