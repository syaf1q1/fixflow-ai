"""FastAPI app: the single backend for the Telegram webhook and the staff website."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.tracing import flush as flush_traces
from app.config import load_settings
from app.job_reminders import check_minutes, reminder_loop
from app.routers import (announcements, audit_log, auth, bookings, complaints, fees, holidays, jobs, maintenance,
                         management, notifications, office, properties, renovations, residents, stats, telegram,
                         test_telegram, users, water)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """While the backend runs, it checks for overdue contractor jobs (FR-32, app/job_reminders.py)."""
    minutes = check_minutes()
    task = asyncio.create_task(reminder_loop(minutes)) if minutes else None
    yield
    flush_traces()
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="HuniOne", version="0.1.0", lifespan=lifespan)

# Only the staff website may call the API from a browser, with its login cookie.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[load_settings().web_base_url],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

app.include_router(telegram.router)  # checked by Telegram's secret token header, not by login
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(complaints.router)
app.include_router(jobs.router)
app.include_router(renovations.router)
app.include_router(audit_log.router)
app.include_router(stats.router)
app.include_router(office.router)
app.include_router(maintenance.router)
app.include_router(fees.router)
app.include_router(bookings.router)
app.include_router(water.router)
app.include_router(properties.router)
app.include_router(management.router)
app.include_router(residents.router)
app.include_router(announcements.router)
app.include_router(holidays.router)  # FR-56
app.include_router(notifications.router)  # FR-57
app.include_router(test_telegram.page)  # FR-53: the Fake Telegram website, only with FAKE_TELEGRAM=on
app.include_router(test_telegram.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Used by Docker and the load test to check the backend is up."""
    return {"status": "ok"}
