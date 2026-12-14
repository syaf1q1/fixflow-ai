"""The structured output the AI must return. Invalid output is retried once, then marked "not sorted"."""

from typing import Literal

from pydantic import BaseModel, Field

ComplaintType = Literal[
    "plumbing", "electrical", "lift", "security", "cleanliness", "facilities", "noise", "renovation", "other"
]
Urgency = Literal["low", "normal", "high", "emergency"]
Location = Literal["common_area", "own_unit", "unknown"]
RequestType = Literal["report_problem", "ask_rule", "request_permission", "other"]
SuggestedRoute = Literal["auto_reply", "staff", "approval"]


class Classification(BaseModel):
    complaint_type: ComplaintType
    urgency: Urgency
    location: Location = Field(description="Common property, inside the resident's own unit, or not clear")
    request_type: RequestType
    suggested_route: SuggestedRoute = Field(description="Only a suggestion: app/ai/routing.py makes the final choice")
    reason: str = Field(max_length=300, description="One short sentence explaining the choice")


class RulePick(BaseModel):
    """Which of the house rules found by the search really answers the message (Day 3 step 2)."""

    rule_ref: str | None = Field(description="Exactly one of the given rule numbers, e.g. 'Rule 4.1', or null")
    reason: str = Field(max_length=300)


class Draft(BaseModel):
    reply_to_resident: str = Field(max_length=1000)
    job_note_for_contractor: str = Field(max_length=500)
    rule_quoted: str | None = Field(default=None, description="Exact house rule used, or None")


class RenovationSummary(BaseModel):
    """AI summary of a /renovate application for staff. Date checks are done in code (app/renovation.py)."""

    summary: str = Field(max_length=500)
    rules_that_apply: list[str] = Field(description="Rule numbers, e.g. ['Rule 1.1', 'Rule 1.3']")
    concerns: list[str] = Field(default_factory=list, description="Possible problems for staff to check")


class SameProblemPick(BaseModel):
    """Which open ticket (if any) is about the same common-area problem as a new message (Day 7, FR-30)."""

    same_as: str | None = Field(description="Exactly one of the given ticket numbers, e.g. 'FF-000412', or null")
    reason: str = Field(max_length=300)
