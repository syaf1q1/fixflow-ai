"""Development only: fetch the bot's messages by polling Telegram.

Telegram cannot reach a backend on localhost, so on the laptop we ask Telegram for new messages instead.
Run in its own window (Anaconda Prompt, backend folder, fixflow environment):
    python -m app.bot.polling
Stop with Ctrl+C. When HuniOne is deployed online, the webhook (app/routers/telegram.py) is used instead.
"""

import asyncio

import httpx

from app.bot.handlers import handle_update
from app.bot.telegram_api import delete_webhook, get_updates


async def main() -> None:
    await delete_webhook()
    print("HuniOne bot is polling Telegram. Send a message to the bot. Ctrl+C to stop.")
    offset = 0
    while True:
        try:
            updates = await get_updates(offset)
        except httpx.HTTPError as error:
            # Print only the error type: the full error contains the URL, and the URL contains the bot token.
            print(f"Telegram not reachable ({type(error).__name__}). Trying again in 5 seconds.")
            await asyncio.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1  # mark as read, even if it fails, so one bad message cannot block the bot
            try:
                await handle_update(update)
            except httpx.HTTPError as error:
                print(f"Update {update['update_id']}: could not reply ({type(error).__name__}).")
            except Exception as error:  # noqa: BLE001 - keep the bot running and show what went wrong
                print(f"Update {update['update_id']} failed: {error!r}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Stopped.")