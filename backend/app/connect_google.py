"""Connect the management office's Google Calendar and Gmail to Composio (FR-52). Run once (Anaconda, backend):

    python -m app.connect_google

Needs COMPOSIO_API_KEY and COMPOSIO_USER_ID in .env (COMPOSIO_USER_ID is any fixed name you choose for the office,
for example fixflow-office). It prints one sign-in link for Google Calendar and one for Gmail: open each in the
browser, sign in with the MANAGEMENT OFFICE's Google account (not a resident's) and allow access. Bookings are then
added to that account's calendar and confirmation emails are sent from it. Run it again to check the connection.
"""

import os
import sys

TOOLKITS = (("googlecalendar", "Google Calendar"), ("gmail", "Gmail"))


def main() -> int:
    if not os.getenv("COMPOSIO_API_KEY") or not os.getenv("COMPOSIO_USER_ID"):
        print("Put COMPOSIO_API_KEY and COMPOSIO_USER_ID in .env first (see .env.example).")
        return 1
    from composio import Composio  # noqa: PLC0415

    composio = Composio(api_key=os.getenv("COMPOSIO_API_KEY"))
    user_id = os.getenv("COMPOSIO_USER_ID")
    for toolkit, name in TOOLKITS:
        try:
            request = composio.toolkits.authorize(user_id=user_id, toolkit=toolkit)
        except Exception as error:  # noqa: BLE001 - e.g. already connected
            print(f"{name}: {type(error).__name__}: {str(error)[:200]}")
            continue
        url = getattr(request, "redirect_url", None)
        if not url:
            print(f"{name}: already connected.")
            continue
        print(f"\n{name}: open this link and sign in with the management office's Google account:\n{url}")
        print("Waiting for you to finish (up to 3 minutes)...")
        try:
            request.wait_for_connection(timeout=180)
            print(f"{name}: connected.")
        except Exception as error:  # noqa: BLE001
            print(f"{name}: not connected yet ({type(error).__name__}). Run this again after signing in.")
    return 0


if __name__ == "__main__":
    from dotenv import load_dotenv  # noqa: PLC0415

    load_dotenv()
    sys.exit(main())
