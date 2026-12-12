"""Check that a webhook request really comes from Telegram.

When the webhook is set with `secret_token`, Telegram adds the header
X-Telegram-Bot-Api-Secret-Token to every request. Anyone else calling our URL will not know it.
"""

import hmac


def is_valid_telegram_secret(received: str | None, expected: str) -> bool:
    if not received or not expected:
        return False
    # compare_digest takes the same time for every wrong guess, so the secret cannot be guessed by timing.
    return hmac.compare_digest(received.encode(), expected.encode())
