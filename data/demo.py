"""
Demo mode data layer.

Exposes the same data needed by the app's pages but loads from pre-saved
static files in demo/data/ instead of hitting any API. Zero network calls.

Called by the /demo/* routes in web/routes/, which hand the results to the
same compute/render helpers the live routes use.

All functions are simple file loaders — no session, no league_key parameter
needed because the demo snapshot is fixed.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from data import parquet

_DATA_DIR = Path(__file__).parent.parent / "demo" / "data"

DEMO_LEAGUE_KEY = "demo.l.000000"


# ---------------------------------------------------------------------------
# League context
# ---------------------------------------------------------------------------

def get_demo_league_context() -> dict:
    """
    Return a league dict matching the shape of get_user_hockey_leagues() output.

    Loaded from demo/data/league_meta.json so the real league name and season
    are used rather than placeholder values.
    """
    meta = _load_json("league_meta.json")
    return {
        "league_key": DEMO_LEAGUE_KEY,
        "league_id": "000000",
        "league_name": meta.get("league_name", "Demo League"),
        "scoring_type": "head",
        "season": meta.get("season", 2025),
        "start_week": meta.get("start_week", 1),
        "start_date": meta.get("start_date", "2024-10-08"),
        "end_date": meta.get("end_date", "2025-04-13"),
        "num_teams": meta.get("num_teams"),
        "current_week": int(meta.get("snapshot_week", 14)),
    }


def get_current_week() -> int:
    """Return the snapshot week number stored in league_meta.json."""
    meta = _load_json("league_meta.json")
    return int(meta.get("snapshot_week", 14))


# ---------------------------------------------------------------------------
# Matchup data
# ---------------------------------------------------------------------------

def get_matchups() -> pd.DataFrame:
    """Load matchup history from demo/data/matchups.parquet."""
    path = _DATA_DIR / "matchups.parquet"
    if not path.exists():
        return pd.DataFrame()
    return parquet.read(path)


# ---------------------------------------------------------------------------
# Stat categories
# ---------------------------------------------------------------------------

def get_stat_categories() -> list[dict]:
    """Load stat category metadata from demo/data/stat_categories.json."""
    return _load_json("stat_categories.json")


# ---------------------------------------------------------------------------
# Player pools
# ---------------------------------------------------------------------------

def load_season_pool() -> pd.DataFrame:
    """Load the full available-player pool with season stats."""
    path = _DATA_DIR / "players_season.parquet"
    if not path.exists():
        return pd.DataFrame()
    return parquet.read(path)


def load_lastmonth_pool() -> pd.DataFrame:
    """Load the full available-player pool with last-30-day stats."""
    path = _DATA_DIR / "players_lastmonth.parquet"
    if not path.exists():
        return pd.DataFrame()
    return parquet.read(path)


def load_prev_season_pool() -> pd.DataFrame:
    """
    Last season's (2024-25) totals + games_played for the demo's skaters, keyed by
    this season's player keys. Demo counterpart of data.players.fetch_prev_season_batch.
    Built from NHL game logs by name; rookies have no row.
    """
    path = _DATA_DIR / "players_prev_season.parquet"
    if not path.exists():
        return pd.DataFrame()
    return parquet.read(path)


# ---------------------------------------------------------------------------
# Schedule / games remaining
# ---------------------------------------------------------------------------

def get_games_remaining() -> dict[str, int]:
    """
    Return a team_abbr → games_remaining mapping snapshotted at demo week.

    This is used by the waiver wire page to show games remaining this week.
    In demo mode the values are fixed from the snapshot.
    """
    data = _load_json("games_remaining.json")
    return {k: int(v) for k, v in data.items()}


# The demo week is Mon 2026-01-05 to Sun 2026-01-11, viewed as of Wednesday:
# games on and after this date are "remaining" (games_remaining.json matches).
DEMO_TODAY = date(2026, 1, 7)
DEMO_WEEK = (date(2026, 1, 5), date(2026, 1, 11))


def load_nightly_slate() -> dict[str, list[str]]:
    """
    The demo week's whole-league slate, {"YYYY-MM-DD": [nhl_abbr, ...]}, from the
    real NHL schedule (demo/data/nightly_slate.json). Demo counterpart of
    data.schedule.get_nightly_slate(include_finished=True).
    """
    data = _load_json("nightly_slate.json")
    return {d: list(teams) for d, teams in data.items()}


def load_week_slates() -> dict[str, dict[str, list[str]]]:
    """Demo counterpart of data.schedule.get_week_slates()."""
    full = load_nightly_slate()
    today = DEMO_TODAY.isoformat()
    return {"full": full, "remaining": {d: t for d, t in full.items() if d >= today}}


def load_next_week_slate() -> tuple[dict[str, list[str]], date, date]:
    """(slate, start, end) for the week after the demo week. Demo counterpart of
    data.schedule.get_week_slates(next week)["full"]: the snapshot has no next week,
    so the demo week's real schedule is replayed seven days later."""
    shift = timedelta(days=7)
    slate = {
        (date.fromisoformat(d) + shift).isoformat(): teams
        for d, teams in load_nightly_slate().items()
    }
    return slate, DEMO_WEEK[0] + shift, DEMO_WEEK[1] + shift


# ---------------------------------------------------------------------------
# Week projection demo data
# ---------------------------------------------------------------------------

def get_projection_context() -> dict:
    """
    Return the demo week projection context dict.

    Shape:
        {current_week, stat_categories, teams, live_stats_rows, scoreboard}

    Loaded from demo/data/projection_context.json (generated by
    scripts/extend_demo_data.py and committed to the repo).
    """
    return _load_json("projection_context.json")


def get_projection_pair_data() -> dict:
    """
    Return the demo roster/schedule data for the projection matchup pair.

    Shape:
        {my_team_key, opp_team_key, my_roster, opp_roster,
         lastmonth_stats, games_remaining}

    Loaded from demo/data/projection_pair_data.json (generated by
    scripts/extend_demo_data.py and committed to the repo).
    """
    return _load_json("projection_pair_data.json")


def get_team_games_lastmonth() -> dict[str, int]:
    """
    NHL games each team played in the window the demo's "lastmonth" stats cover,
    keyed by Yahoo abbr. Demo counterpart of data.schedule.get_team_games_lastmonth().
    The demo pool is really a whole earlier season (skaters show ~75 GP), so each
    team's count is its busiest skater's games played (the pool-wide max where a team
    has no regular in the demo pair). From demo/data/team_games_lastmonth.json.
    """
    return {k: int(v) for k, v in _load_json("team_games_lastmonth.json").items()}


def get_roster_positions() -> list[dict]:
    """The demo league's roster positions. Demo counterpart of the roster_positions
    data.client parses from /settings. The snapshot didn't keep them, so they are read
    off its rosters: 4 C, 4 LW, 4 RW, 6 D and 2 G starters, then bench and IR."""
    return [
        {"position": "C", "count": 4, "is_starting_position": "1"},
        {"position": "LW", "count": 4, "is_starting_position": "1"},
        {"position": "RW", "count": 4, "is_starting_position": "1"},
        {"position": "D", "count": 6, "is_starting_position": "1"},
        {"position": "G", "count": 2, "is_starting_position": "1"},
        {"position": "BN", "count": 4, "is_starting_position": "0"},
        {"position": "IR+", "count": 2, "is_starting_position": "0"},
    ]


def get_my_team_key() -> str | None:
    """The demo visitor's own team: the "my team" side of the projection pair.

    Demo counterpart of data.leagues.get_my_team_keys().
    """
    return get_projection_pair_data().get("my_team_key")


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _load_json(filename: str) -> dict | list:
    path = _DATA_DIR / filename
    if not path.exists():
        return {}
    with open(path) as f:
        return json.load(f)
