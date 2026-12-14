"""Try the house rules search (needs a working OPENAI_API_KEY, and the rules loaded with
`python -m app.ai.house_rules`).

    python -m app.ai.try_rules "Can I renovate on Sunday?"
"""

import sys

from app.ai import house_rules
from app.ai.llm import remove_tags
from app.ai.masking import mask_personal_data


def main() -> None:
    question = " ".join(sys.argv[1:]).strip()
    if not question:
        print('Usage: python -m app.ai.try_rules "your question"')
        return
    masked = remove_tags(mask_personal_data(question))
    print("Search found (closest first):")
    for match in house_rules.search_rules(masked):
        print(f"  {match.rule_ref}  distance {match.distance:.3f}  {match.text[:70]}")
    chosen = house_rules.pick_rule(masked)
    print("AI chose      :", f"{chosen.rule_ref}: {chosen.text}" if chosen else "none -> 'not found in the house rules'")


if __name__ == "__main__":
    main()
