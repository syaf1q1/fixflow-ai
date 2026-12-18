"""Emergency rules (FR-11): fixed code, not AI.

These run AFTER the AI. They can only raise urgency to "emergency", never lower it, so an emergency is
caught even when the AI is wrong or has been tricked. Keywords are in English and Malay, plus common
Mandarin and Tamil words (FR-51).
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

# FR-51: Mandarin and Tamil. Chinese and Tamil have no spaces between words, so no \b here. The message is also
# translated to English and checked again, so these short lists only make the common cases instant.
NATIVE_PATTERNS: dict[str, list[str]] = {
    "fire": ["火灾", "着火", "失火", "起火", "冒烟", "浓烟", "烧起来", "தீ விபத்து", "தீப்பிடி", "தீப்பற்றி", "புகை வருகிறது"],
    "flood": ["水灾", "淹水", "水管爆", "爆水管", "வெள்ளம்", "குழாய் வெடி"],
    "gas_leak": ["煤气泄漏", "燃气泄漏", "漏煤气", "漏气味", "闻到煤气", "எரிவாயு கசிவு", "கேஸ் கசிவு"],
    "electric_shock": ["触电", "电击", "漏电", "冒火花", "மின்சார அதிர்ச்சி", "மின் அதிர்ச்சி", "ஷாக் அடித"],
    "lift_trapped": ["困在电梯", "被困电梯", "电梯里被困", "电梯困人", "关在电梯", "லிஃப்டில் சிக்கி", "லிப்டில் சிக்கி", "மின்தூக்கியில் சிக்கி"],
}
for _name, _words in NATIVE_PATTERNS.items():
    EMERGENCY_PATTERNS[_name] = EMERGENCY_PATTERNS[_name] + [re.escape(w) for w in _words]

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
