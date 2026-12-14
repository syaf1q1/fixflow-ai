"""Fake Telegram and fake OpenAI for the load test, so it sends no real messages and costs nothing.

Run (Anaconda Prompt, fixflow folder, fixflow environment):
    python load_test/fake_services.py
It listens on http://127.0.0.1:8099. Start the backend for the load test with
    TELEGRAM_API_BASE=http://127.0.0.1:8099 and OPENAI_BASE_URL=http://127.0.0.1:8099/v1
(see docs/TESTING.md, section 3). FAKE_AI_SECONDS (default 2.5) is how long each fake AI answer takes:
the real model took about 5.4 s for a whole complaint (two AI calls), so 2.5 s per call is realistic.
"""

import asyncio
import json
import os

import uvicorn
from fastapi import FastAPI, Request

AI_SECONDS = float(os.getenv("FAKE_AI_SECONDS", "2.5"))
app = FastAPI(title="Fake Telegram + OpenAI (load test only)")
counts = {"telegram": 0, "ai": 0}

CLASSIFY = {"complaint_type": "electrical", "urgency": "normal", "location": "common_area",
            "request_type": "report_problem", "suggested_route": "staff", "reason": "Load test answer."}
DRAFT = {"reply_to_resident": "Thank you, the office will check it.",
         "job_note_for_contractor": "Corridor light level 3 broken.", "rule_quoted": None}


@app.post("/bot{token}/{method}")
async def telegram(token: str, method: str) -> dict:
    counts["telegram"] += 1
    return {"ok": True, "result": True}


@app.post("/v1/chat/completions")
async def chat(request: Request) -> dict:
    counts["ai"] += 1
    body = await request.json()
    prompt = body["messages"][-1]["content"]
    await asyncio.sleep(AI_SECONDS)  # like waiting for the real model
    answer = DRAFT if "reply_to_resident" in prompt else CLASSIFY
    return {
        "id": "fake", "object": "chat.completion", "created": 0, "model": body.get("model", "fake"),
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": json.dumps(answer)}}],
        "usage": {"prompt_tokens": 700, "completion_tokens": 90, "total_tokens": 790},
    }


@app.get("/counts")
def get_counts() -> dict:
    return counts


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8099, log_level="warning")
