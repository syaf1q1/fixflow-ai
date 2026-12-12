"""Emergency rules (FR-11): fixed code, not AI.

These run AFTER the AI. They can only raise urgency to "emergency", never lower it, so an emergency is
caught even when the AI is wrong or has been tricked. Keywords are in English and Malay.
Add new keywords here and a test in tests/test_rules.py at the same time.
"""

import re

URGENCY_ORDER = ["low", "normal", "high", "emergency"]

EMERGENCY_PATTERNS: dict[str, list[str]] = {
    # Not the bare word "asap": in English it means "as soon as possible" ("please fix asap").
    "fire": [r"\bfire\b", r"\bsmoke\b", r"\bkebakaran\b", r"\bterbakar\b", r"\bberasap\b", r"\bbau asap\b"],
    "flood": [r"\bflood(ing|ed)?\b", r"\bbanjir\b", r"\bpipe burst\b", r"\bpaip pecah\b"],
    "gas_leak": [r"\bgas leak\b", r"\bsmell(s)? (of )?gas\b", r"\bbocor gas\b", r"\bgas bocor\b"],
    "electric_shock": [r"\belectric shock\b", r"\belectrocut", r"\bkejutan elektrik\b", r"\brenjatan elektrik\b",
                       r"\bsparks?\b", r"\bpercikan api\b"],
    # A person must be trapped: "lift button stuck" is not an emergency.
    "lift_trapped": [r"\b(stuck|trapped) in(side)? (the )?lift\b",
                     r"\b(someone|people|person|child|kid|orang|budak)\b.{0,30}\b(stuck|trapped)\b.{0,20}\blift\b",
                     r"\b(terperangkap|terkandas|tersangkut) dalam lif\b",
                     r"\b(orang|budak)\b.{0,30}\b(terperangkap|terkandas|tersangkut)\b"],
}

_COMPILED = {name: [re.compile(p, re.IGNORECASE) for p in pats] for name, pats in EMERGENCY_PATTERNS.items()}


def find_emergencies(text: str) -> list[str]:
    """Return the names of every emergency rule the text matches (empty list if none)."""
    return [name for name, patterns in _COMPILED.items() if any(p.search(text) for p in patterns)]


def apply_emergency_rules(ai_urgency: str, text: str) -> tuple[str, list[str]]:
    """Combine the AI's urgency with the rules. Returns (final_urgency, matched_rules).

    An unknown urgency from the AI is treated as "normal", so bad AI output cannot hide a complaint.
    """
    urgency = ai_urgency if ai_urgency in URGENCY_ORDER else "normal"
    matched = find_emergencies(text)
    if matched:
        return "emergency", matched
    return urgency, matched
