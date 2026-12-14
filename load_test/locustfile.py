"""Load test (Day 6, NFR-08). How many residents and staff can FixFlow serve at the same time?

Never run this against the real Telegram or OpenAI: start the backend with the fake services (docs/TESTING.md, 3).

    python load_test/fake_services.py                     # window 1: fake Telegram + OpenAI on port 8099
    (backend with TELEGRAM_API_BASE / OPENAI_BASE_URL)     # window 2: see docs/TESTING.md, section 3
    python load_test/test_data.py                         # 500 fake residents
    locust -f load_test/locustfile.py --host http://localhost:8000 --headless -u 50 -r 5 -t 2m
    python load_test/test_data.py --clean                 # remove the fake residents and their tickets

Residents send Telegram updates to the webhook (with the secret from .env, never printed).
Staff log in and use the monitoring screen and ticket pages (load-staff@load-test.fixflow.test, made by test_data.py).
"""

import itertools
import os
import random
from pathlib import Path

from dotenv import dotenv_values
from locust import HttpUser, between, task

ENV = {**dotenv_values(Path(__file__).resolve().parents[1] / ".env"), **os.environ}
SECRET = ENV.get("TELEGRAM_WEBHOOK_SECRET", "")
STAFF_PASSWORD = ENV.get("SEED_DEMO_PASSWORD", "")
FIRST_RESIDENT, RESIDENTS = 950000001, 500
COMPLAINTS = [
    "Lampu koridor level 3 rosak, gelap waktu malam",
    "Corridor light at level 7 keeps blinking",
    "Paip bocor di lobi Blok A",
    "Lif Blok B berbunyi pelik bila naik",
    "Sampah tidak dikutip di bilik sampah tingkat 5",
]
update_ids = itertools.count(1)


class Resident(HttpUser):
    """A resident on Telegram. Each one has their own Telegram id, so the per-resident limit (5/min) is realistic."""

    weight = 4
    wait_time = between(5, 15)

    def on_start(self) -> None:
        self.telegram_id = FIRST_RESIDENT + random.randrange(RESIDENTS)

    def send(self, message_text: str, name: str) -> None:
        update = {
            "update_id": next(update_ids),
            "message": {
                "message_id": next(update_ids),
                "from": {"id": self.telegram_id, "is_bot": False, "first_name": "Load"},
                "chat": {"id": self.telegram_id, "type": "private"},
                "date": 0,
                "text": message_text,
            },
        }
        self.client.post("/telegram/webhook", json=update, name=name,
                         headers={"X-Telegram-Bot-Api-Secret-Token": SECRET})

    @task(3)
    def complaint(self) -> None:
        self.send(random.choice(COMPLAINTS), "webhook: new complaint (AI)")

    @task(2)
    def status(self) -> None:
        self.send("/status", "webhook: /status")


class Staff(HttpUser):
    """A JMB office worker with the monitoring screen open."""

    weight = 1
    wait_time = between(3, 8)

    def on_start(self) -> None:
        response = self.client.post("/auth/login", json={"email": "load-staff@load-test.fixflow.test", "password": STAFF_PASSWORD},
                                    name="staff: login")
        self.ticket_ids = []
        if response.status_code != 200:
            raise RuntimeError("Staff login failed: run python load_test/test_data.py first.")

    @task(4)
    def monitoring_screen(self) -> None:  # the page refreshes the list and the tiles together
        rows = self.client.get("/complaints", name="staff: ticket list").json()
        self.client.get("/complaints/summary", name="staff: count tiles")
        # Only open load-test tickets, so real tickets get no extra "viewed" rows in the audit log.
        self.ticket_ids = [row["id"] for row in rows if row["preview"] in COMPLAINTS][:20]

    @task(1)
    def ticket_page(self) -> None:
        if self.ticket_ids:
            self.client.get(f"/complaints/{random.choice(self.ticket_ids)}", name="staff: ticket page")
