"""FastAPI app: the single backend for the Telegram webhook and the staff website."""

from fastapi import FastAPI

from app.routers import auth, complaints, jobs, renovations, telegram

app = FastAPI(title="FixFlow AI", version="0.1.0")

app.include_router(telegram.router)
app.include_router(auth.router)
app.include_router(complaints.router)
app.include_router(jobs.router)
app.include_router(renovations.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Used by Docker and the load test to check the backend is up."""
    return {"status": "ok"}
