"""
Postgres (Supabase) backend for sessions and the Yahoo data cache.

Used when DATABASE_URL is set, which is how the app runs on Vercel. Vercel
functions keep nothing on disk between requests and can run several copies of
the app at once, so everything the app remembers lives here instead of in
SQLite and parquet files (docs/DECISIONS.md 2026-12-05).

Connections come from one small pool per running copy of the app. DATABASE_URL
should be Supabase's transaction pooler (port 6543): it hands out a server
connection per transaction, which suits short-lived serverless copies, but it
can't keep prepared statements, so they are turned off (prepare_threshold=None).
"""

from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_SCHEMA_PATH = Path(__file__).parent / "schema_postgres.sql"

_pool: ConnectionPool | None = None
_pool_guard = threading.Lock()


def database_url() -> str | None:
    """The Postgres URL, or None when the app should use SQLite and local files."""
    return os.environ.get("DATABASE_URL") or None


def get_pool() -> ConnectionPool:
    """The process-wide pool, opened on first use."""
    global _pool
    with _pool_guard:
        if _pool is None:
            _pool = ConnectionPool(
                database_url(),
                min_size=1,
                max_size=5,
                # A copy of the app can sit idle long enough for the pooler to drop
                # its connections; check each one before handing it out.
                check=ConnectionPool.check_connection,
                max_idle=120,
                # Fail a request after 10 s rather than hang if Postgres is unreachable.
                timeout=10,
                kwargs={"prepare_threshold": None, "row_factory": dict_row},
                open=True,
            )
        return _pool


class PgConnection:
    """
    A pooled connection with the small sqlite3 surface the routes use:
    execute(sql, params) with `?` placeholders, commit(), close(), and rows
    readable by column name. Keeping that surface means the route handlers
    don't care which database is behind them.

    The pooled connection is taken on first use, so a request that never touches
    the database (a logged-out visitor on the landing page) never waits on it.
    """

    def __init__(self, pool: ConnectionPool):
        self._pool = pool
        self._conn = None

    def _c(self):
        if self._conn is None:
            self._conn = self._pool.getconn()
        return self._conn

    def execute(self, sql: str, params: tuple = ()):
        return self._c().execute(sql.replace("?", "%s"), params)

    def executescript(self, script: str) -> None:
        # No parameters, so psycopg sends it as one simple query: several statements are fine.
        self._c().execute(script)

    def commit(self) -> None:
        if self._conn is not None:
            self._conn.commit()

    def close(self) -> None:
        if self._conn is None:
            return
        # The pool rolls back anything left open before reusing the connection.
        self._pool.putconn(self._conn)
        self._conn = None


def init_schema(conn: PgConnection) -> None:
    """Create the tables if missing. Safe to run on every cold start."""
    conn.executescript(_SCHEMA_PATH.read_text())
    conn.commit()


class PostgresCacheStore:
    """
    The Yahoo data cache in the `cache_entries` table: one row per
    (scope, data_type), where scope is a league key or the shared tier, and
    payload is the parquet bytes (NULL for bookkeeping marks with no data).

    Plugged into data/cache.py with cache.set_store(); data/cache.py keeps the
    parquet format and staleness rules, this class only stores bytes.

    Reads skip re-downloading an unchanged payload: each copy of the app keeps the
    last bytes it saw per entry, and asks Postgres to send the payload only if
    updated_at has moved since.
    """

    _MEMO_LIMIT = 256

    def __init__(self, pool_getter=get_pool):
        self._pool_getter = pool_getter
        self._memo: dict[tuple[str, str], tuple[datetime, bytes]] = {}

    def _conn(self) -> PgConnection:
        return PgConnection(self._pool_getter())

    def read(self, scope: str, data_type: str) -> bytes | None:
        key = (scope, data_type)
        seen = self._memo.get(key)
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT updated_at, payload IS NULL AS empty,"
                " CASE WHEN updated_at = ? THEN NULL ELSE payload END AS payload"
                " FROM cache_entries WHERE scope = ? AND data_type = ?",
                (seen[0] if seen else None, scope, data_type),
            ).fetchone()
            conn.commit()
        finally:
            conn.close()
        if row is None or row["empty"]:
            return None
        if row["payload"] is None:  # unchanged since we last read it
            return seen[1]
        payload = bytes(row["payload"])
        if len(self._memo) >= self._MEMO_LIMIT:
            self._memo.clear()
        self._memo[key] = (row["updated_at"], payload)
        return payload

    def write(self, scope: str, data_type: str, payload: bytes, ts: datetime) -> None:
        conn = self._conn()
        try:
            self._upsert(conn, scope, data_type, payload, ts)
            conn.commit()
        finally:
            conn.close()

    def mark(self, scope: str, name: str, ts: datetime) -> None:
        """Record a timestamp with no payload (keeps any payload already there)."""
        conn = self._conn()
        try:
            conn.execute(
                "INSERT INTO cache_entries (scope, data_type, payload, updated_at)"
                " VALUES (?, ?, NULL, ?)"
                " ON CONFLICT (scope, data_type) DO UPDATE SET updated_at = EXCLUDED.updated_at",
                (scope, name, ts),
            )
            conn.commit()
        finally:
            conn.close()

    def last_updated(self, scope: str, data_type: str) -> datetime | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT updated_at FROM cache_entries WHERE scope = ? AND data_type = ?",
                (scope, data_type),
            ).fetchone()
            conn.commit()
        finally:
            conn.close()
        return None if row is None else row["updated_at"]

    def update(self, scope: str, data_type: str, merge, ts: datetime) -> bytes:
        """
        Read-modify-write one entry: merge(existing bytes or None) returns the new
        bytes. A transaction-scoped advisory lock on the entry serialises updates
        across every copy of the app, so two concurrent upserts can't drop each
        other's rows. The lock is released at commit.
        """
        conn = self._conn()
        try:
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(?, 0))",
                (f"{scope}/{data_type}",),
            )
            row = conn.execute(
                "SELECT payload FROM cache_entries WHERE scope = ? AND data_type = ?",
                (scope, data_type),
            ).fetchone()
            existing = None if row is None or row["payload"] is None else bytes(row["payload"])
            payload = merge(existing)
            self._upsert(conn, scope, data_type, payload, ts)
            conn.commit()
            return payload
        finally:
            conn.close()

    @staticmethod
    def _upsert(conn: PgConnection, scope: str, data_type: str, payload: bytes, ts: datetime) -> None:
        conn.execute(
            "INSERT INTO cache_entries (scope, data_type, payload, updated_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT (scope, data_type) DO UPDATE"
            " SET payload = EXCLUDED.payload, updated_at = EXCLUDED.updated_at",
            (scope, data_type, payload, ts),
        )
