"""Audit log (FR-25): who did what. Never put passwords, tokens or codes in here."""

from sqlalchemy import Connection, text


def audit(conn: Connection, actor_type: str, actor_id: int | None, action: str, target: str | None = None) -> None:
    conn.execute(
        text("INSERT INTO audit_log (actor_type, actor_id, action, target) VALUES (:t, :id, :a, :g)"),
        {"t": actor_type, "id": actor_id, "a": action, "g": target},
    )
