"""
Session database connection factory for the Fantasy Hockey web app.

With DATABASE_URL set (production on Vercel), connections come from the
Postgres pool in db/postgres.py. Otherwise (local runs and tests) it opens
SQLite in WAL mode. Both give rows readable by column name and accept `?`
placeholders, so route handlers work unchanged on either.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Generator

_DEFAULT_DB_PATH = "./app.db"
_SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def db_dep() -> Generator:
    """FastAPI dependency: open a DB connection and close it after the response."""
    conn = get_db()
    try:
        yield conn
    finally:
        conn.close()


def get_db(path: str | None = None):
    """
    Open and return a session DB connection.

    Postgres when DATABASE_URL is set (and no explicit path is given); otherwise
    SQLite in WAL mode at path, defaulting to the DB_PATH env var, then ./app.db.
    """
    from db import postgres

    if path is None and postgres.database_url():
        return postgres.PgConnection(postgres.get_pool())
    resolved = path or os.environ.get("DB_PATH", _DEFAULT_DB_PATH)
    Path(resolved).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(resolved, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn) -> None:
    """Create the tables if missing. Safe to call on every startup."""
    from db import postgres

    if isinstance(conn, postgres.PgConnection):
        postgres.init_schema(conn)
        return
    conn.executescript(_SCHEMA_PATH.read_text())
    # SQLite DBs made before league_key existed lack the column.
    try:
        conn.execute("ALTER TABLE user_sessions ADD COLUMN league_key TEXT")
    except sqlite3.OperationalError:
        pass  # column already exists
    conn.commit()


# Matches the session cookie's max-age in web/routes/auth.py: after this the
# browser has dropped the cookie, so the row can never be used again.
SESSION_MAX_AGE_SECONDS = 30 * 24 * 3600


def prune_expired(conn, now: float) -> tuple[int, int]:
    """
    Delete sessions older than the cookie lifetime and expired OAuth nonces.
    Returns (sessions_deleted, states_deleted). Run at startup.
    """
    sessions = conn.execute(
        "DELETE FROM user_sessions WHERE created_at < ?", (now - SESSION_MAX_AGE_SECONDS,)
    ).rowcount
    states = conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now,)).rowcount
    conn.commit()
    return sessions, states
