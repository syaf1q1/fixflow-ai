"""Database connection.

Rule: parameterised SQL only. Write  text("SELECT * FROM complaints WHERE id = :id")  and pass {"id": value}.
Never build SQL with f-strings or + on user text (that is how SQL injection happens).
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Connection, Engine, create_engine

from app.config import load_settings


@lru_cache
def get_engine() -> Engine:
    # connect_timeout: fail after 5 seconds with a clear error instead of waiting forever if the database is down.
    return create_engine(load_settings().database_url, pool_pre_ping=True, connect_args={"connect_timeout": 5})


def get_db() -> Iterator[Connection]:
    """FastAPI dependency: one connection per request, committed at the end."""
    with get_engine().begin() as conn:
        yield conn
