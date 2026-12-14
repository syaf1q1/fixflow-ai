"""FastAPI app: the single backend for the Telegram webhook and the staff website."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import load_settings
from app.routers import audit_log, auth, complaints, jobs, renovations, telegram, users

app = FastAPI(title="FixFlow AI", version="0.1.0")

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


@app.get("/health")
def health() -> dict[str, str]:
    """Used by Docker and the load test to check the backend is up."""
    return {"status": "ok"}
