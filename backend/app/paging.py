"""Server-side pages for the long lists (tickets, jobs, accounts, renovations, audit log).

The database filters and sorts the FULL matching set, counts it, and only then cuts out one page, so a row can
never fall outside the list just because newer rows exist (for example an old open emergency).

Paging is opt-in: with ?page=N the answer is {"items": [...], "total": 247, "page": 2, "page_size": 25}.
Without it the endpoint returns the first rows as a plain list (as before), already in the server's order.
Every list SQL selects `count(*) OVER () AS total_count` and ends with `LIMIT :limit OFFSET :offset`.
"""

from collections.abc import Sequence
from typing import Any

from fastapi import Query
from sqlalchemy import Connection, text

MAX_PAGE_SIZE = 100
PageArg = Query(default=None, ge=1, le=100_000, description="1, 2, 3 ... Without it: a plain list (no paging).")
SizeArg = Query(default=25, ge=1, le=MAX_PAGE_SIZE, description="Rows per page: 10, 25, 50 or 100 (the board uses 5)")


def window(page: int | None, page_size: int, default_limit: int) -> dict[str, int]:
    """The LIMIT and OFFSET for the SQL."""
    if page is None:
        return {"limit": default_limit, "offset": 0}
    return {"limit": page_size, "offset": (page - 1) * page_size}


def answer(conn: Connection, sql: str, params: dict[str, Any], rows: Sequence[Any], items: list[Any],
           page: int | None, page_size: int) -> Any:
    """A plain list without ?page, else the page with the total (every row carries total_count).
    A page past the end has no rows: the same query runs again for row 1 only, to read the total."""
    if page is None:
        return items
    if rows:
        total = _total(rows[0])
    else:
        first = conn.execute(text(sql), {**params, "limit": 1, "offset": 0}).first() if page > 1 else None
        total = _total(first) if first is not None else 0
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def _total(row: Any) -> int:
    return getattr(row, "_mapping", row)["total_count"]
