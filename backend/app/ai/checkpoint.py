"""Where LangGraph keeps a paused workflow (Day 3 step 4): Postgres, so an approval survives a restart.

The tables (checkpoints, checkpoint_blobs, checkpoint_writes, checkpoint_migrations) are created by
setup() the first time. Each complaint has its own "thread": complaint-<id>.
"""

from functools import lru_cache

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import load_settings


def thread_config(complaint_id: int) -> dict:
    return {"configurable": {"thread_id": f"complaint-{complaint_id}"}}


@lru_cache
def postgres_saver() -> PostgresSaver:
    # SQLAlchemy writes "postgresql+psycopg://"; psycopg itself wants "postgresql://".
    url = load_settings().database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    pool = ConnectionPool(
        url, min_size=1, max_size=4, open=True,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row, "connect_timeout": 5},
    )
    saver = PostgresSaver(pool)
    saver.setup()
    return saver
