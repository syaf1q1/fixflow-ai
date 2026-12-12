"""Load test (Day 6). Run:  locust -f load_test/locustfile.py --host http://localhost:8000

Install Locust separately (pip install locust); it is not needed to run the app.
"""

import os

from locust import HttpUser, between, task

SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")


class ResidentUser(HttpUser):
    wait_time = between(1, 3)

    @task(1)
    def health(self) -> None:
        self.client.get("/health")

    @task(3)
    def send_complaint(self) -> None:
        # TODO (Day 6): use a test resident's Telegram user id that exists in the seed data.
        update = {
            "update_id": 1,
            "message": {
                "message_id": 1,
                "from": {"id": 900000001, "is_bot": False, "first_name": "Load"},
                "chat": {"id": 900000001, "type": "private"},
                "date": 0,
                "text": "Load test: corridor light broken at level 3",
            },
        }
        self.client.post(
            "/telegram/webhook",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": SECRET},
        )
