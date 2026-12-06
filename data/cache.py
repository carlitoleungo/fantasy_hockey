"""
Local parquet cache for cross-session data persistence.

Files live at {CACHE_DIR}/{league_key}/{data_type}.parquet.

last_updated.json lives alongside the parquet files and tracks write timestamps
per data type, so callers can implement delta-fetch and staleness logic without
reading the parquet files themselves.

All timestamps are stored as UTC ISO 8601 strings and returned as timezone-aware
datetime objects.

Concurrency: route handlers are sync `def`, so FastAPI runs them in a threadpool
and cache writes genuinely interleave. Every write goes to a temp file in the
target directory and is moved onto the target with os.replace(), which is atomic
within a filesystem — a reader therefore never observes a partial file and needs
no lock. The read-modify-write paths (upsert_lastmonth_cache, _write_meta)
are serialised by a per-league threading.Lock. That is sufficient only because the
app runs a single uvicorn worker (docs/DECISIONS.md 2026-04-10 and 2026-07-23).

Pluggable store: in production (Vercel) there is no lasting disk and several
copies of the app run at once, so web/main.py plugs in a store with set_store()
(db/postgres.py PostgresCacheStore). With a store set, this module still owns the
parquet format, keys and staleness rules, and the store only keeps bytes and
timestamps and serialises update() across copies. With no store, the files above
are used. A store is an object with:
  read(scope, data_type) -> bytes | None
  write(scope, data_type, payload: bytes, ts)
  mark(scope, name, ts)
  last_updated(scope, data_type) -> datetime | None
  update(scope, data_type, merge: bytes|None -> bytes, ts) -> bytes
where scope is the league key, or SHARED_DIR for the shared tier.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from data import parquet

CACHE_DIR = os.environ.get("CACHE_DIR", ".cache")

# Directory for league-independent data (passed as league_key=None): last-30-day
# player stats, keyed by category set. See the lastmonth functions below.
SHARED_DIR = "_shared"


# ---------------------------------------------------------------------------
# Store selection
# ---------------------------------------------------------------------------

_store = None


def set_store(store) -> None:
    """Use store for all cache reads and writes (None goes back to local files)."""
    global _store
    _store = store


def _scope(league_key: str | None) -> str:
    return SHARED_DIR if league_key is None else league_key


def _to_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    parquet.write(df, buf)
    return buf.getvalue()


def _from_bytes(payload: bytes | None) -> pd.DataFrame | None:
    return None if payload is None else parquet.read(io.BytesIO(payload))


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def _league_dir(league_key: str | None) -> Path:
    """Return the cache directory for a league, or the shared tier if None."""
    return Path(CACHE_DIR) / (SHARED_DIR if league_key is None else league_key)


def _parquet_path(league_key: str | None, data_type: str) -> Path:
    """Return the Path for a league's parquet file of the given data type."""
    return _league_dir(league_key) / f"{data_type}.parquet"


def _meta_path(league_key: str | None) -> Path:
    """Return the Path for a league's last_updated.json metadata file."""
    return _league_dir(league_key) / "last_updated.json"


def _ensure_dir(league_key: str | None) -> None:
    """Create the cache directory for the league if it doesn't exist."""
    _league_dir(league_key).mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Write serialisation
# ---------------------------------------------------------------------------

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(league_key: str | None) -> threading.Lock:
    """Return the write lock for a league, creating it on first use."""
    key = SHARED_DIR if league_key is None else league_key
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _locks[key] = lock
        return lock


def _atomic_write(path: Path, write_to) -> None:
    """
    Write via write_to(tmp_path), then move onto path atomically.

    The temp file is created in the target's own directory so os.replace()
    stays within one filesystem, which is what makes it atomic.
    """
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        write_to(tmp)
        # Flush the bytes to disk before the rename: otherwise a machine restart
        # can leave the renamed file present but truncated.
        with open(tmp, "rb") as f:
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _write_parquet(path: Path, df: pd.DataFrame) -> None:
    _atomic_write(path, lambda tmp: parquet.write(df, tmp))


def _write_json(path: Path, payload: dict) -> None:
    def dump(tmp: Path) -> None:
        with open(tmp, "w") as f:
            json.dump(payload, f, indent=2)

    _atomic_write(path, dump)


# ---------------------------------------------------------------------------
# Timestamp helpers
# ---------------------------------------------------------------------------

def _now() -> datetime:
    """Return the current UTC datetime."""
    return datetime.now(timezone.utc)


def _read_meta(league_key: str | None) -> dict:
    """Load the last_updated metadata for a league, returning {} if absent."""
    path = _meta_path(league_key)
    if not path.exists():
        return {}
    with open(path) as f:
        return json.load(f)


def _write_meta_unlocked(league_key: str | None, data_type: str, ts: datetime) -> None:
    """_write_meta body, for callers already holding the league's write lock."""
    meta = _read_meta(league_key)
    meta[data_type] = ts.isoformat()
    _ensure_dir(league_key)
    _write_json(_meta_path(league_key), meta)


def _write_meta(league_key: str | None, data_type: str, ts: datetime) -> None:
    """Record a write timestamp for data_type in the league's metadata file."""
    if _store is not None:
        _store.mark(_scope(league_key), data_type, ts)
        return
    with _lock_for(league_key):
        _write_meta_unlocked(league_key, data_type, ts)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def read(league_key: str | None, data_type: str) -> pd.DataFrame | None:
    """
    Load a parquet file. Returns None if the file doesn't exist.

    Reads through one open file handle rather than passing the path: given a
    path, the reader may open the file more than once, and a write that lands in
    between swaps the file underneath it, giving a truncated read. A handle
    pins the inode, so the reader always sees one complete file.
    """
    if _store is not None:
        return _from_bytes(_store.read(_scope(league_key), data_type))
    path = _parquet_path(league_key, data_type)
    try:
        f = open(path, "rb")
    except FileNotFoundError:
        return None
    with f:
        return parquet.read(f)


def _write_unlocked(league_key: str | None, data_type: str, df: pd.DataFrame) -> None:
    """write() body, for callers already holding the league's write lock."""
    _ensure_dir(league_key)
    _write_parquet(_parquet_path(league_key, data_type), df)
    _write_meta_unlocked(league_key, data_type, _now())


def write(league_key: str | None, data_type: str, df: pd.DataFrame) -> None:
    """Write/overwrite a parquet file and update last_updated.json."""
    if _store is not None:
        _store.write(_scope(league_key), data_type, _to_bytes(df), _now())
        return
    with _lock_for(league_key):
        _write_unlocked(league_key, data_type, df)


def last_updated(league_key: str | None, data_type: str) -> datetime | None:
    """Return the UTC datetime of the last write, or None if never written."""
    if _store is not None:
        return _store.last_updated(_scope(league_key), data_type)
    meta = _read_meta(league_key)
    if data_type not in meta:
        return None
    return datetime.fromisoformat(meta[data_type])


def update(league_key: str | None, data_type: str, merge) -> pd.DataFrame:
    """
    Read-modify-write a parquet under the league's lock: merge(existing) gets the
    cached frame (or None) and returns the frame to write. Two concurrent
    updates are serialised, so neither can drop the other's rows.
    """
    if _store is not None:
        merged: list[pd.DataFrame] = []

        def merge_bytes(existing: bytes | None) -> bytes:
            merged[:] = [merge(_from_bytes(existing))]
            return _to_bytes(merged[0])

        _store.update(_scope(league_key), data_type, merge_bytes, _now())
        return merged[0]
    with _lock_for(league_key):
        df = merge(read(league_key, data_type))
        _write_unlocked(league_key, data_type, df)
        return df


def sweep_stale_temp_files(max_age_seconds: float = 3600) -> int:
    """
    Delete leftover `.tmp` files from writes interrupted by a crash or restart.
    Only files older than max_age_seconds go, so a write in flight is never
    touched. Returns how many were removed. Run once at startup.
    """
    root = Path(CACHE_DIR)
    if _store is not None or not root.exists():
        return 0
    cutoff = _now().timestamp() - max_age_seconds
    removed = 0
    for tmp in root.glob("*/.*.tmp"):
        try:
            if tmp.stat().st_mtime < cutoff:
                tmp.unlink()
                removed += 1
        except FileNotFoundError:
            pass
    return removed


def mark(league_key: str | None, name: str) -> None:
    """Record that an event called `name` happened now (read back with last_updated).

    For fetch bookkeeping that has no parquet of its own, such as when a
    finished week was last re-fetched.
    """
    _write_meta(league_key, name, _now())


def is_stale(league_key: str | None, data_type: str, max_age_hours: float) -> bool:
    """
    Return True if the cache is older than max_age_hours, or doesn't exist.
    Used by callers to decide whether to re-fetch from the API.
    """
    ts = last_updated(league_key, data_type)
    if ts is None:
        return True
    return (_now() - ts).total_seconds() > max_age_hours * 3600


# ---------------------------------------------------------------------------
# Player pool cache (waiver wire)
# ---------------------------------------------------------------------------
# Season pools are keyed by (league_key, position, stat_name) — each is a
# 25-row parquet representing the top-25 available players sorted by that stat.
# The lastmonth cache is a single growing parquet per league, keyed by player_key.

# A second kind of slice, "recent", holds the top 25 by the last 30 days (Yahoo's
# sort_type=lastmonth; the rows still carry season totals). Only the Rising filter reads it.

def _pool_key(position: str, stat_name: str, sort: str = "season") -> str:
    """Build a safe data_type string for a (position, stat_name) pool."""
    safe_stat = stat_name.replace(" ", "_").replace("/", "_")
    safe_pos = position if position and position != "All" else "All"
    return f"ww_{sort}__{safe_pos}__{safe_stat}"


def read_player_pool(
    league_key: str, position: str, stat_name: str, sort: str = "season"
) -> "pd.DataFrame | None":
    """Load a cached pool slice ("season" or "recent"). Returns None if absent."""
    return read(league_key, _pool_key(position, stat_name, sort))


def write_player_pool(
    league_key: str, position: str, stat_name: str, df: "pd.DataFrame", sort: str = "season"
) -> None:
    """Write a pool slice ("season" or "recent")."""
    write(league_key, _pool_key(position, stat_name, sort), df)


def is_player_pool_stale(
    league_key: str, position: str, stat_name: str, max_age_hours: float = 24, sort: str = "season"
) -> bool:
    """True if the pool slice is older than max_age_hours or doesn't exist."""
    return is_stale(league_key, _pool_key(position, stat_name, sort), max_age_hours)


# Last-30-day player stats are the same in every league that scores the same
# categories, so they live in the shared tier (CACHE_DIR/_shared/), one file per
# category set: "ww_lastmonth__<scope>". Leagues with identical categories share
# one file and one round of Yahoo calls (owner's call, 2026-12-02).

def lastmonth_scope(stat_ids) -> str:
    """Short, stable key for a league's set of scoring stat ids."""
    joined = ",".join(sorted(str(s) for s in stat_ids))
    return hashlib.sha1(joined.encode()).hexdigest()[:12]


def _lastmonth_type(scope: str) -> str:
    return f"ww_lastmonth__{scope}"


def read_lastmonth_cache(scope: str) -> "pd.DataFrame | None":
    """Load the shared lastmonth stats for a category set. Returns None if absent."""
    return read(None, _lastmonth_type(scope))


def upsert_lastmonth_cache(scope: str, df: "pd.DataFrame") -> None:
    """
    Merge new lastmonth rows into the shared cache, replacing existing
    player_key rows. Newer rows (from df) win over existing rows.
    """
    def merge(existing: "pd.DataFrame | None") -> "pd.DataFrame":
        if existing is None or existing.empty:
            return df
        kept = existing[~existing["player_key"].isin(df["player_key"])]
        return pd.concat([kept, df], ignore_index=True)

    update(None, _lastmonth_type(scope), merge)


def is_lastmonth_stale(scope: str, max_age_hours: float = 24) -> bool:
    """True if the shared lastmonth cache is older than max_age_hours or absent."""
    return is_stale(None, _lastmonth_type(scope), max_age_hours)


# Season-to-date and last-season player totals (spec 050 projected pace) follow the
# lastmonth pattern: shared tier, one growing file per category set, keyed by
# player_key. "season" refreshes daily. "prevseason" never changes, so it never goes
# stale: each player is fetched once and kept (only players missing from the file are
# fetched). The scope includes last season's game key, so a new season starts a new file.
PLAYER_STATS_KINDS = {"season": 24, "prevseason": None}


def _player_stats_type(kind: str, scope: str) -> str:
    if kind not in PLAYER_STATS_KINDS:
        raise ValueError(f"unknown player stats kind: {kind}")
    return f"ww_{kind}stats__{scope}"


def read_player_stats_cache(kind: str, scope: str) -> "pd.DataFrame | None":
    """Load shared season/prevseason player totals for a category set."""
    return read(None, _player_stats_type(kind, scope))


def upsert_player_stats_cache(kind: str, scope: str, df: "pd.DataFrame") -> None:
    """Merge rows into the shared season/prevseason cache (new rows win)."""
    def merge(existing: "pd.DataFrame | None") -> "pd.DataFrame":
        if existing is None or existing.empty:
            return df
        kept = existing[~existing["player_key"].isin(df["player_key"])]
        return pd.concat([kept, df], ignore_index=True)

    update(None, _player_stats_type(kind, scope), merge)


def is_player_stats_stale(kind: str, scope: str) -> bool:
    """True if the shared cache is absent, or (season only) past its max age."""
    max_age = PLAYER_STATS_KINDS[kind]
    if max_age is None:
        return read(None, _player_stats_type(kind, scope)) is None
    return is_stale(None, _player_stats_type(kind, scope), max_age)
