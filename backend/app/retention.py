"""NFR-09 / PDPA 2010: closed complaints are deleted 12 months after they were closed.

    python -m app.retention            # shows how many would be deleted (changes nothing)
    python -m app.retention --delete   # deletes them

Run from the backend folder. Online, run it once a day (docs/DEPLOYMENT.md). Deleted for each old ticket:
the complaint text and AI answers, its timeline, contractor jobs, its photos and any saved AI workflow state.
Kept, because they hold no resident text: the AI cost rows (ai_runs, unlinked from the ticket) and the
audit log (FR-25), which gets one row saying how many tickets were deleted.
Open tickets are never deleted, however old they are.
"""

import argparse
import os
from dataclasses import dataclass, field

from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_engine
from app.photos import delete_photo

FINISHED = ("closed", "rejected", "auto_replied")  # the statuses that set closed_at
# LangGraph's tables for paused approval tickets. They exist only after the first approval ticket.
CHECKPOINT_DELETES = {
    "checkpoint_writes": "DELETE FROM checkpoint_writes WHERE thread_id = ANY(:threads)",
    "checkpoint_blobs": "DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:threads)",
    "checkpoints": "DELETE FROM checkpoints WHERE thread_id = ANY(:threads)",
}


def retention_months() -> int:
    return int(os.getenv("RETENTION_MONTHS", "12"))


@dataclass
class Result:
    complaint_ids: list[int] = field(default_factory=list)
    photos: list[str] = field(default_factory=list)


def find_old(conn: Connection, months: int) -> Result:
    rows = conn.execute(
        text("SELECT id, photo_path FROM complaints WHERE status = ANY(:finished) AND closed_at IS NOT NULL "
             "AND closed_at < now() - make_interval(months => :m) ORDER BY id FOR UPDATE"),
        {"finished": list(FINISHED), "m": months},
    ).all()
    result = Result([row.id for row in rows], [row.photo_path for row in rows if row.photo_path])
    if result.complaint_ids:
        result.photos += conn.execute(
            text("SELECT photo_path FROM jobs WHERE complaint_id = ANY(:ids) AND photo_path IS NOT NULL"),
            {"ids": result.complaint_ids},
        ).scalars().all()
    return result


def delete_old(conn: Connection, months: int) -> Result:
    """Deletes in one transaction. Photo files are removed by the caller after the commit."""
    result = find_old(conn, months)
    ids = {"ids": result.complaint_ids}
    if not result.complaint_ids:
        return result
    conn.execute(text("DELETE FROM complaint_events WHERE complaint_id = ANY(:ids)"), ids)
    conn.execute(text("DELETE FROM jobs WHERE complaint_id = ANY(:ids)"), ids)
    conn.execute(text("UPDATE ai_runs SET complaint_id = NULL WHERE complaint_id = ANY(:ids)"), ids)
    threads = {"threads": [f"complaint-{i}" for i in result.complaint_ids]}
    for table, statement in CHECKPOINT_DELETES.items():
        if conn.execute(text("SELECT to_regclass(:t)"), {"t": table}).scalar_one() is not None:
            conn.execute(text(statement), threads)
    conn.execute(text("DELETE FROM complaints WHERE id = ANY(:ids)"), ids)
    audit(conn, "system", None, "retention_delete", f"complaints:{len(result.complaint_ids)}")
    return result


def run(delete: bool, months: int | None = None) -> Result:
    months = retention_months() if months is None else months
    engine = get_engine()
    if not delete:
        with engine.connect() as conn:
            return find_old(conn, months)
    with engine.begin() as conn:
        result = delete_old(conn, months)
    for name in result.photos:  # after the commit, so a failed delete never loses a photo of a kept ticket
        delete_photo(name)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Delete complaints closed more than 12 months ago (NFR-09).")
    parser.add_argument("--delete", action="store_true", help="really delete (without it: only count)")
    args = parser.parse_args()
    months = retention_months()
    result = run(args.delete, months)
    count, photos = len(result.complaint_ids), len(result.photos)
    if args.delete:
        print(f"Deleted {count} complaints closed more than {months} months ago, and {photos} photos.")
    else:
        print(f"{count} complaints closed more than {months} months ago would be deleted ({photos} photos). "
              "Nothing changed. Add --delete to delete them.")


if __name__ == "__main__":
    main()
