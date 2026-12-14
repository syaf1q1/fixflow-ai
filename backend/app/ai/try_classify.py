"""Try the AI sorting step from the command line (needs a working OPENAI_API_KEY in .env).

    python -m app.ai.try_classify "Lif blok B rosak sejak pagi, call me 012-345 6789"

Shows what is sent to the AI (personal data masked) and what comes back. The run is logged in ai_runs.
"""

import sys

from app.ai.graph import classify_node, mask_node


def main() -> None:
    complaint = " ".join(sys.argv[1:]).strip()
    if not complaint:
        print('Usage: python -m app.ai.try_classify "your complaint text"')
        return
    state = {"original_text": complaint}
    state.update(mask_node(state))
    print("Sent to the AI :", state["masked_text"])
    result = classify_node(state)
    if not result["ai_ok"]:
        print("AI result      : no usable answer -> this complaint would go to staff as 'not_sorted'")
        return
    for key in ("complaint_type", "ai_urgency", "location", "request_type", "suggested_route", "route_reasons"):
        print(f"{key:15}: {result[key]}")


if __name__ == "__main__":
    main()
