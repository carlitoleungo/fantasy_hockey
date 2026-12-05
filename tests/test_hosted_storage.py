"""
Tests for hosted storage: sessions and the Yahoo data cache in Postgres (Vercel +
Supabase), and data/cache.py's pluggable store.

The store-plumbing tests run everywhere with an in-memory store. The Postgres
tests need a scratch database and are skipped unless TEST_DATABASE_URL is set,
for example:
  TEST_DATABASE_URL=postgresql://postgres@localhost:5433/postgres pytest tests/test_hosted_storage.py
They drop and recreate the app's tables in that database.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from data import cache

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
LEAGUE = "465.l.1234"


class MemoryStore:
    """Minimal in-memory store with the interface data/cache.py expects."""

    def __init__(self):
        self.rows: dict[tuple[str, str], tuple[bytes | None, datetime]] = {}
        self.lock = threading.Lock()

    def read(self, scope, data_type):
        row = self.rows.get((scope, data_type))
        return None if row is None else row[0]

    def write(self, scope, data_type, payload, ts):
        self.rows[(scope, data_type)] = (payload, ts)

    def mark(self, scope, name, ts):
        payload = self.rows.get((scope, name), (None, ts))[0]
        self.rows[(scope, name)] = (payload, ts)

    def last_updated(self, scope, data_type):
        row = self.rows.get((scope, data_type))
        return None if row is None else row[1]

    def update(self, scope, data_type, merge, ts):
        with self.lock:
            payload = merge(self.read(scope, data_type))
            self.write(scope, data_type, payload, ts)
            return payload


def players(keys, value=1.0):
    return pd.DataFrame({"player_key": list(keys), "goals": [value] * len(keys)})


@pytest.fixture()
def memory_store(tmp_path, monkeypatch):
    # Point the file cache somewhere empty, so a fall-through to files would show up.
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path))
    store = MemoryStore()
    cache.set_store(store)
    yield store
    cache.set_store(None)


# ---------------------------------------------------------------------------
# data/cache.py with a store plugged in
# ---------------------------------------------------------------------------

def test_store_round_trips_a_frame_and_writes_no_files(memory_store, tmp_path):
    df = players(["a", "b"])
    cache.write(LEAGUE, "matchups", df)

    pd.testing.assert_frame_equal(cache.read(LEAGUE, "matchups"), df)
    assert cache.last_updated(LEAGUE, "matchups") is not None
    assert list(tmp_path.iterdir()) == []


def test_store_missing_entry_reads_none_and_is_stale(memory_store):
    assert cache.read(LEAGUE, "matchups") is None
    assert cache.last_updated(LEAGUE, "matchups") is None
    assert cache.is_stale(LEAGUE, "matchups", max_age_hours=24)


def test_store_shared_tier_uses_shared_scope(memory_store):
    cache.upsert_lastmonth_cache("abc", players(["a"]))
    assert (cache.SHARED_DIR, "ww_lastmonth__abc") in memory_store.rows


def test_store_mark_records_time_without_data(memory_store):
    cache.mark(LEAGUE, "week_refetch")
    assert cache.last_updated(LEAGUE, "week_refetch") is not None
    assert cache.read(LEAGUE, "week_refetch") is None


def test_store_upsert_merges_and_new_rows_win(memory_store):
    cache.upsert_lastmonth_cache("abc", players(["a", "b"], 1.0))
    cache.upsert_lastmonth_cache("abc", players(["b", "c"], 2.0))

    result = cache.read_lastmonth_cache("abc").set_index("player_key")["goals"].to_dict()
    assert result == {"a": 1.0, "b": 2.0, "c": 2.0}


def test_store_prevseason_never_goes_stale_once_written(memory_store):
    assert cache.is_player_stats_stale("prevseason", "abc")
    cache.upsert_player_stats_cache("prevseason", "abc", players(["a"]))
    assert not cache.is_player_stats_stale("prevseason", "abc")


def test_store_skips_temp_file_sweep(memory_store):
    assert cache.sweep_stale_temp_files() == 0


# ---------------------------------------------------------------------------
# Postgres (skipped without TEST_DATABASE_URL)
# ---------------------------------------------------------------------------

needs_postgres = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="set TEST_DATABASE_URL to run Postgres tests"
)


@pytest.fixture()
def pg(monkeypatch):
    """A fresh schema in the scratch database, with DATABASE_URL pointing at it."""
    from db import postgres

    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setattr(postgres, "_pool", None)
    pool = postgres.get_pool()
    with pool.connection() as conn:
        conn.execute("DROP TABLE IF EXISTS oauth_states, user_sessions, cache_entries")
    conn = postgres.PgConnection(pool)
    postgres.init_schema(conn)
    conn.close()
    yield pool
    pool.close()
    postgres._pool = None


@needs_postgres
def test_pg_schema_is_safe_to_apply_twice(pg):
    from db.connection import get_db, init_db

    conn = get_db()
    init_db(conn)
    init_db(conn)
    conn.close()


@needs_postgres
def test_pg_connection_accepts_question_mark_params_and_named_rows(pg):
    from db.connection import get_db

    conn = get_db()
    conn.execute(
        "INSERT INTO user_sessions (session_id, access_token, expires_at, created_at)"
        " VALUES (?, ?, ?, ?)",
        ("sid", "tok", 1.5, time.time()),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM user_sessions WHERE session_id = ?", ("sid",)).fetchone()
    conn.close()
    assert row["access_token"] == "tok"
    assert row["expires_at"] == 1.5


@needs_postgres
def test_pg_keeps_full_epoch_precision(pg):
    """Token expiry times are epoch seconds with fractions; REAL would round them."""
    from db.connection import get_db

    ts = 1765000000.123456
    conn = get_db()
    conn.execute("INSERT INTO oauth_states (state, expires_at) VALUES (?, ?)", ("s", ts))
    conn.commit()
    assert conn.execute("SELECT expires_at FROM oauth_states").fetchone()["expires_at"] == ts
    conn.close()


@needs_postgres
def test_pg_prune_expired(pg):
    from db.connection import SESSION_MAX_AGE_SECONDS, get_db, prune_expired

    now = time.time()
    conn = get_db()
    conn.execute(
        "INSERT INTO user_sessions (session_id, created_at) VALUES (?, ?), (?, ?)",
        ("old", now - SESSION_MAX_AGE_SECONDS - 10, "new", now),
    )
    conn.execute("INSERT INTO oauth_states (state, expires_at) VALUES (?, ?)", ("gone", now - 1))
    conn.commit()
    assert prune_expired(conn, now) == (1, 1)
    conn.close()


@needs_postgres
def test_pg_sign_in_flow_end_to_end(pg):
    """Login stores a nonce, the callback swaps it for a session, and the session
    cookie then opens a signed-in page: all through Postgres."""
    from web.main import app

    client = TestClient(app, follow_redirects=False)
    with patch("web.routes.auth.get_auth_url", return_value=("https://login.yahoo.com/x", "st8")):
        assert client.get("/auth/login").status_code == 302

    tokens = {"access_token": "acc", "refresh_token": "ref", "expires_at": time.time() + 3600}
    with patch("web.routes.auth.exchange_code", return_value=tokens):
        response = client.get("/auth/callback?code=c&state=st8")
    assert response.status_code == 302
    session_id = response.cookies.get("session_id")
    assert session_id

    with patch("web.routes.home.get_user_hockey_leagues", return_value=[]):
        home = client.get("/", cookies={"session_id": session_id})
    assert home.status_code == 200

    # The nonce is single-use.
    with patch("web.routes.auth.exchange_code", return_value=tokens):
        assert client.get("/auth/callback?code=c&state=st8").status_code == 400


@pytest.fixture()
def pg_store(pg, tmp_path, monkeypatch):
    from db.postgres import PostgresCacheStore

    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path))
    store = PostgresCacheStore()
    cache.set_store(store)
    yield store
    cache.set_store(None)


@needs_postgres
def test_pg_cache_round_trip_and_mark(pg_store, tmp_path):
    df = players(["a", "b"])
    cache.write(LEAGUE, "matchups", df)
    pd.testing.assert_frame_equal(cache.read(LEAGUE, "matchups"), df)
    assert not cache.is_stale(LEAGUE, "matchups", max_age_hours=1)

    cache.mark(LEAGUE, "matchups")  # a mark never erases data already there
    pd.testing.assert_frame_equal(cache.read(LEAGUE, "matchups"), df)

    cache.mark(LEAGUE, "refetch")
    assert cache.read(LEAGUE, "refetch") is None
    assert cache.last_updated(LEAGUE, "refetch") is not None
    assert list(tmp_path.iterdir()) == []


@needs_postgres
def test_pg_cache_timestamps_follow_the_app_clock(pg_store, monkeypatch):
    fixed = datetime(2026, 1, 2, 3, 4, 5, 678901, tzinfo=timezone.utc)
    monkeypatch.setattr(cache, "_now", lambda: fixed)
    cache.write(LEAGUE, "matchups", players(["a"]))
    assert cache.last_updated(LEAGUE, "matchups") == fixed
    monkeypatch.setattr(cache, "_now", lambda: fixed + timedelta(hours=25))
    assert cache.is_stale(LEAGUE, "matchups", max_age_hours=24)


@needs_postgres
def test_pg_cache_read_sees_another_copys_write(pg_store):
    """Two copies of the app (two stores) share the table; the reader's memo of
    old bytes must not hide a newer write."""
    from db.postgres import PostgresCacheStore

    other = PostgresCacheStore()
    cache.write(LEAGUE, "matchups", players(["a"]))
    assert list(cache.read(LEAGUE, "matchups")["player_key"]) == ["a"]
    assert list(cache.read(LEAGUE, "matchups")["player_key"]) == ["a"]  # memo hit

    other.write(LEAGUE, "matchups", cache._to_bytes(players(["z"])), cache._now())
    assert list(cache.read(LEAGUE, "matchups")["player_key"]) == ["z"]


@needs_postgres
def test_pg_concurrent_upserts_from_two_copies_keep_every_row(pg_store):
    """The advisory lock serialises read-modify-write across copies of the app."""
    from db.postgres import PostgresCacheStore

    stores = [pg_store, PostgresCacheStore()]
    errors = []

    def upsert(i):
        try:
            store = stores[i % 2]
            payload = cache._to_bytes(players([f"p{i}"]))

            def merge(existing):
                time.sleep(0.02)  # widen the race window
                if existing is None:
                    return payload
                both = pd.concat([cache._from_bytes(existing), players([f"p{i}"])])
                return cache._to_bytes(both)

            store.update(cache.SHARED_DIR, "ww_lastmonth__x", merge, cache._now())
        except Exception as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=upsert, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    keys = set(cache.read_lastmonth_cache("x")["player_key"])
    assert keys == {f"p{i}" for i in range(8)}


def test_app_starts_and_serves_demo_when_database_is_unreachable(monkeypatch):
    """A paused or unreachable Supabase must not take down the demo or landing page."""
    from db import postgres
    from web.main import app

    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none?connect_timeout=1")
    monkeypatch.setattr(postgres, "_pool", None)
    monkeypatch.setattr(postgres.ConnectionPool, "__init__", _fast_failing_pool_init(postgres))
    try:
        with TestClient(app) as client:  # runs the lifespan
            assert client.get("/health").status_code == 200
            assert client.get("/demo/overview").status_code == 200
            assert client.get("/").status_code == 200
    finally:
        if postgres._pool is not None:
            postgres._pool.close()
        postgres._pool = None


def _fast_failing_pool_init(postgres):
    original = postgres.ConnectionPool.__init__

    def init(self, *args, **kwargs):
        kwargs["timeout"] = 1
        kwargs["min_size"] = 0
        original(self, *args, **kwargs)

    return init
