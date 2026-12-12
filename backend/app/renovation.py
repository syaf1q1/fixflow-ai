"""Code checks for a private renovation application (/renovate). See docs/WORKFLOWS.md, section 4.2.

Code checks the dates; the AI only writes a summary for staff; staff approve or reject.
Public holidays are not checked (out of scope); the permit message reminds the owner of Rule 1.1.
"""

from datetime import date

NOTICE_DAYS = 7  # Rule 1.2: apply at least 7 days before work starts
MAX_DAYS = 90  # Rule 1.5: one permit covers at most 90 days
MAX_WORKERS = 10  # Rule 1.4: at most 10 workers registered per permit


def check_renovation(applied_on: date, start: date, end: date, workers: int) -> list[str]:
    """Return a list of problems (empty = no problems). Each problem names the house rule it breaks."""
    problems: list[str] = []
    if (start - applied_on).days < NOTICE_DAYS:
        problems.append("start_too_soon (Rule 1.2)")
    if end < start:
        problems.append("end_before_start")
    elif (end - start).days + 1 > MAX_DAYS:
        problems.append("too_long (Rule 1.5)")
    if workers < 1:
        problems.append("no_workers")
    elif workers > MAX_WORKERS:
        problems.append("too_many_workers (Rule 1.4)")
    return problems
