"""
Tests for POST /api/waiver/players and POST /demo/api/waiver/players (019a + 019b).

Covers:
- _merge_pool unit test
- empty-state (stats=[])
- authenticated POST returns table
- unauthenticated POST → 401 (RequiresLogin → 302)
- demo POST returns table, no cache writes, no Yahoo calls
- pagination: page=0 ≤25 rows; page=1 next slice; page=99 on 30-row set clamped
- period="Last 30 days": games_played column, footer text, games-remaining column
- period="Last 30 days" fallback when lm_pool is empty
- period="Last 30 days" fallback when get_matchups returns None
- period="Last 30 days" fallback when get_current_matchup raises
- demo mode Last 30 days: no cache writes, no Yahoo calls
"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import requests

from fastapi.testclient import TestClient

from db.connection import db_dep
from tests.helpers import insert_session, make_db
from web.main import app
from web.routes.waiver import PAGE_SIZE, _merge_pool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _insert_session(conn, session_id="sid-test", league_key="419.l.11111"):
    insert_session(conn, session_id, league_key)


def _make_season_pool(n: int = 30) -> pd.DataFrame:
    """Produce a minimal season pool DataFrame with n rows."""
    rows = []
    for i in range(n):
        rows.append({
            "player_key": f"nhl.p.{i}",
            "player_name": f"Player {i}",
            "team_abbr": "TOR",
            "display_position": "C",
            "status": "",
            "Goals": float(n - i),
            "Assists": float(i),
        })
    return pd.DataFrame(rows)


def _make_stat_categories() -> list[dict]:
    return [
        {"stat_id": "1", "stat_name": "Goals", "abbreviation": "G", "is_enabled": True},
        {"stat_id": "2", "stat_name": "Assists", "abbreviation": "A", "is_enabled": True},
    ]


@pytest.fixture(autouse=True)
def _no_live_week_lookup():
    """Clear the in-memory week-dates cache and, unless a test patches it, make the
    current-week lookup fail (so no test reaches the real Yahoo settings call)."""
    from web.routes import waiver as waiver_routes

    waiver_routes._week_dates_cache.clear()
    with patch("web.routes.waiver.get_league_settings", side_effect=ValueError("no live week lookup in tests")):
        yield
    waiver_routes._week_dates_cache.clear()


@pytest.fixture()
def ctx():
    conn = make_db()

    def override_db():
        yield conn

    app.dependency_overrides[db_dep] = override_db
    client = TestClient(app, follow_redirects=False)
    yield conn, client
    app.dependency_overrides.clear()
    conn.close()


# ---------------------------------------------------------------------------
# Unit tests: _merge_pool
# ---------------------------------------------------------------------------

def test_merge_pool_empty_existing():
    existing = pd.DataFrame()
    new_rows = pd.DataFrame([
        {"player_key": "nhl.p.1", "player_name": "A", "Goals": 10.0},
        {"player_key": "nhl.p.2", "player_name": "B", "Goals": 8.0},
    ])
    result = _merge_pool(existing, new_rows)
    assert len(result) == 2
    assert set(result["player_key"]) == {"nhl.p.1", "nhl.p.2"}


def test_merge_pool_empty_new_rows():
    existing = pd.DataFrame([{"player_key": "nhl.p.1", "player_name": "A", "Goals": 10.0}])
    new_rows = pd.DataFrame()
    result = _merge_pool(existing, new_rows)
    assert len(result) == 1
    assert result.iloc[0]["player_key"] == "nhl.p.1"


def test_merge_pool_discards_duplicate_keys():
    existing = pd.DataFrame([{"player_key": "nhl.p.1", "Goals": 10.0}])
    new_rows = pd.DataFrame([
        {"player_key": "nhl.p.1", "Goals": 99.0},  # duplicate — should be discarded
        {"player_key": "nhl.p.2", "Goals": 5.0},   # new — should be kept
    ])
    result = _merge_pool(existing, new_rows)
    assert len(result) == 2
    # existing row for nhl.p.1 wins
    p1 = result[result["player_key"] == "nhl.p.1"].iloc[0]
    assert p1["Goals"] == 10.0


def test_merge_pool_all_duplicates():
    existing = pd.DataFrame([
        {"player_key": "nhl.p.1", "Goals": 10.0},
        {"player_key": "nhl.p.2", "Goals": 7.0},
    ])
    new_rows = pd.DataFrame([
        {"player_key": "nhl.p.1", "Goals": 99.0},
        {"player_key": "nhl.p.2", "Goals": 88.0},
    ])
    result = _merge_pool(existing, new_rows)
    assert len(result) == 2


# ---------------------------------------------------------------------------
# TC1 — POST /api/waiver/players with stats=[] → empty-state, no <table>
# ---------------------------------------------------------------------------

def test_waiver_post_empty_stats_returns_empty_state(ctx):
    conn, client = ctx
    _insert_session(conn)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": [], "period": "Season", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    body = response.text
    assert "Select one or more stat categories above to rank available players." in body
    assert "<table" not in body


# ---------------------------------------------------------------------------
# TC2 — POST /api/waiver/players with stats=["Goals"] → 200 with <table>
# ---------------------------------------------------------------------------

def test_waiver_post_with_stats_returns_table(ctx):
    conn, client = ctx
    _insert_session(conn)

    pool_df = _make_season_pool(5)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=pool_df),
        patch("web.routes.waiver.cache.write_player_pool"),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    assert "<table" in response.text


# ---------------------------------------------------------------------------
# TC3 — POST /api/waiver/players with no session → 302 (RequiresLogin)
# ---------------------------------------------------------------------------

def test_waiver_post_no_cookie_returns_redirect(ctx):
    _, client = ctx
    response = client.post(
        "/api/waiver/players",
        data={"stats": ["Goals"], "period": "Season", "page": "0"},
    )
    # RequiresLogin → 302 to /auth/login
    assert response.status_code == 302
    assert response.headers["location"] == "/auth/login"


# ---------------------------------------------------------------------------
# TC4 — POST /demo/api/waiver/players → 200 with <table>, no Yahoo calls
# ---------------------------------------------------------------------------

def test_demo_waiver_post_returns_table_no_yahoo_calls(ctx):
    _, client = ctx

    pool_df = _make_season_pool(5)

    with (
        patch("data.demo.load_season_pool", return_value=pool_df),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
        )

    assert response.status_code == 200
    assert "<table" in response.text


# ---------------------------------------------------------------------------
# TC5 — Pagination: page=0 returns ≤25 rows; page=1 returns next slice
# ---------------------------------------------------------------------------

def test_waiver_post_pagination_page0_and_page1(ctx):
    conn, client = ctx
    _insert_session(conn)

    pool_df = _make_season_pool(30)

    common_patches = dict(
        make_session=MagicMock(),
        get_league_key="419.l.11111",
        stat_cats=_make_stat_categories(),
        pool=pool_df,
    )

    def _post(page: int):
        with (
            patch("web.routes.waiver.make_session", return_value=MagicMock()),
            patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
            patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
            patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
            patch("web.routes.waiver.fetch_season_pool", return_value=pool_df),
            patch("web.routes.waiver.cache.write_player_pool"),
        ):
            return client.post(
                "/api/waiver/players",
                data={"stats": ["Goals"], "period": "Season", "page": str(page)},
                cookies={"session_id": "sid-test"},
            )

    r0 = _post(0)
    assert r0.status_code == 200
    # Page 0 of 30 players: 25 rows
    assert "Player 0" in r0.text
    assert "Player 24" in r0.text
    assert "Player 25" not in r0.text
    # Footer: page 1 of 2
    assert "Page 1 of 2" in r0.text

    r1 = _post(1)
    assert r1.status_code == 200
    # Page 1 of 30 players: 5 rows
    assert "Player 25" in r1.text
    assert "Player 29" in r1.text
    assert "Player 0" not in r1.text
    assert "Page 2 of 2" in r1.text


# ---------------------------------------------------------------------------
# TC6 — Pagination: page=99 on 30-row set is clamped to last valid page
# ---------------------------------------------------------------------------

def test_waiver_post_page_clamped_to_last(ctx):
    conn, client = ctx
    _insert_session(conn)

    pool_df = _make_season_pool(30)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=pool_df),
        patch("web.routes.waiver.cache.write_player_pool"),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "99"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    body = response.text
    # Clamped to page 1 (index 1, last page): 5 rows
    assert "Player 25" in body
    assert "Page 2 of 2" in body


# ---------------------------------------------------------------------------
# TC7 — Cache hit: no fetch_season_pool call when cache is fresh
# ---------------------------------------------------------------------------

def test_waiver_post_cache_hit_skips_api(ctx):
    conn, client = ctx
    _insert_session(conn)

    pool_df = _make_season_pool(5)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=False),
        patch("web.routes.waiver.cache.read_player_pool", return_value=pool_df),
        patch("web.routes.waiver.fetch_season_pool") as mock_fetch,
        patch("web.routes.waiver.cache.write_player_pool"),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    assert "<table" in response.text
    mock_fetch.assert_not_called()


# ---------------------------------------------------------------------------
# TC8 — Position filter D with stat "Goals" → no rows → empty-state message
# ---------------------------------------------------------------------------

def test_waiver_post_position_no_matching_rows(ctx):
    conn, client = ctx
    _insert_session(conn)

    # All players are C position; filtering for D should return no rows
    pool_df = _make_season_pool(5)  # display_position = "C"

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=pool_df),
        patch("web.routes.waiver.cache.write_player_pool"),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "positions": ["D"], "period": "Season", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    # No rows after D filter — the empty-result message should appear
    assert "No players found" in response.text


# ---------------------------------------------------------------------------
# TC9 — Demo mode: no cache writes occur
# ---------------------------------------------------------------------------

def test_demo_waiver_post_no_cache_writes(ctx):
    _, client = ctx

    pool_df = _make_season_pool(5)

    with (
        patch("data.demo.load_season_pool", return_value=pool_df),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.write_player_pool") as mock_write,
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
        )

    assert response.status_code == 200
    mock_write.assert_not_called()


# ---------------------------------------------------------------------------
# Helpers for 019b tests
# ---------------------------------------------------------------------------

def _make_lastmonth_pool(n: int = 5) -> pd.DataFrame:
    """Minimal lastmonth pool DataFrame — player_key matches _make_season_pool."""
    rows = []
    for i in range(n):
        rows.append({
            "player_key": f"nhl.p.{i}",
            "team_abbr": "TOR",
            "games_played": 10 + i,
            "Goals": float(n - i),
            "Assists": float(i),
        })
    return pd.DataFrame(rows)


def _make_matchups_df() -> pd.DataFrame:
    return pd.DataFrame([{"week": 14, "team": "t.1", "Goals": 5.0}])


def _make_matchup_dict() -> dict:
    return {
        "week_start": "2026-03-23",
        "week_end": "2026-03-29",
        "matchups": [],
    }

def _slates_for(games_remaining: dict[str, int]) -> dict:
    """Week slates in which each team plays its given number of remaining nights,
    all of them busy nights (so no off-night games), in a 32-team league."""
    from data.schedule import to_nhl_abbr

    filler = [f"F{i:02d}" for i in range(30)]
    nights = {f"2026-03-{23 + i}": list(filler) for i in range(7)}
    for abbr, n in games_remaining.items():
        for i in range(n):
            nights[f"2026-03-{23 + i}"].append(to_nhl_abbr(abbr))
    slate = {d: sorted(set(teams)) for d, teams in nights.items()}
    return {"full": slate, "remaining": slate}



# ---------------------------------------------------------------------------
# TC10 — POST with period="Last 30 days": games_played column, footer text
# ---------------------------------------------------------------------------

def test_waiver_post_lastmonth_returns_gp_column_and_footer(ctx):
    conn, client = ctx
    _insert_session(conn)

    season_pool = _make_season_pool(5)
    lm_pool = _make_lastmonth_pool(5)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=season_pool),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.cache.is_lastmonth_stale", return_value=True),
        patch("web.routes.waiver.fetch_lastmonth_batch", return_value=lm_pool),
        patch("web.routes.waiver.cache.upsert_lastmonth_cache"),
        patch("web.routes.waiver.get_league_settings", return_value={"current_week": 14, "start_week": 1, "end_week": 25}),
        patch("web.routes.waiver.get_current_matchup", return_value=_make_matchup_dict()),
        patch("web.routes.waiver.get_week_slates", return_value=_slates_for({"TOR": 3})),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Last 30 days", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    body = response.text
    assert "<table" in body
    assert "Last 30 days" in body
    # Games played moved into the name's title; GR folds into the Week column
    assert ">GP<" not in body and "games played, last 30 days" in body
    assert ">Week<" in body and ">GR<" not in body


# ---------------------------------------------------------------------------
# TC11 — period="Season" unchanged: no GP column, footer reads "season stats"
# ---------------------------------------------------------------------------

def test_waiver_post_season_footer_and_no_gp(ctx):
    conn, client = ctx
    _insert_session(conn)

    pool_df = _make_season_pool(5)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=pool_df),
        patch("web.routes.waiver.cache.write_player_pool"),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    body = response.text
    assert 'data-testid="wv-period">Season<' in body
    assert "Last 30 days" not in body
    assert ">GP<" not in body
    # The week couldn't be resolved (no matchups), so no GR column either.
    assert ">GR<" not in body


def test_waiver_post_season_shows_games_remaining(ctx):
    conn, client = ctx
    _insert_session(conn)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=_make_season_pool(5)),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.get_league_settings", return_value={"current_week": 14, "start_week": 1, "end_week": 25}),
        patch("web.routes.waiver.get_current_matchup", return_value=_make_matchup_dict()),
        patch("web.routes.waiver.get_week_slates", return_value=_slates_for({"TOR": 3})),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    body = response.text
    assert response.status_code == 200
    assert ">Week<" in body and 'class="wv-gr"' in body  # strip then games left
    assert ">GP<" not in body
    assert 'data-testid="week-strip"' in body  # phone layout: week strip instead of "3 left"


def test_week_dates_are_fetched_once_per_day(ctx):
    """Repeat requests reuse the cached week dates: one scoreboard call, not one per request."""
    conn, client = ctx
    _insert_session(conn)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=_make_season_pool(5)),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.get_league_settings", return_value={"current_week": 14, "start_week": 1, "end_week": 25}),
        patch("web.routes.waiver.get_current_matchup", return_value=_make_matchup_dict()) as mock_matchup,
        patch("web.routes.waiver.get_week_slates", return_value=_slates_for({"TOR": 3})),
    ):
        for _ in range(3):
            response = client.post(
                "/api/waiver/players",
                data={"stats": ["Goals"], "period": "Season", "page": "0"},
                cookies={"session_id": "sid-test"},
            )
            assert response.status_code == 200

    assert mock_matchup.call_count == 1


def test_demo_rest_of_week_projects_last30_pace(ctx):
    """Rest of week = last-30 per-game pace x games left, ranked and shown to one decimal."""
    _, client = ctx

    season_pool = _make_season_pool(3)
    lm_pool = pd.DataFrame([
        # 10 goals in 10 games, 2 left -> 2.0
        {"player_key": "nhl.p.0", "games_played": 10, "Goals": 10.0, "Assists": 0.0},
        # 6 goals in 10 games, 4 left -> 2.4 (ranks first despite fewer goals)
        {"player_key": "nhl.p.1", "games_played": 10, "Goals": 6.0, "Assists": 0.0},
        # team unknown this week -> dash, ranked last
        {"player_key": "nhl.p.2", "games_played": 10, "Goals": 9.0, "Assists": 0.0},
    ])
    season_pool.loc[1, "team_abbr"] = "EDM"
    season_pool.loc[2, "team_abbr"] = "XXX"

    with (
        patch("data.demo.load_season_pool", return_value=season_pool),
        patch("data.demo.load_lastmonth_pool", return_value=lm_pool),
        patch("data.demo.load_week_slates", return_value=_slates_for({"TOR": 2, "EDM": 4})),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Rest of week", "page": "0"},
        )

    body = response.text
    assert response.status_code == 200
    assert "Projected rest of week" in body
    assert ">Week<" in body
    assert body.index("Player 1") < body.index("Player 0") < body.index("Player 2")
    assert ">2.4</td>" in body
    assert ">2.0</td>" in body


def test_rest_of_week_without_games_remaining_says_so(ctx):
    _, client = ctx

    with (
        patch("data.demo.load_season_pool", return_value=_make_season_pool(3)),
        patch("data.demo.load_lastmonth_pool", return_value=_make_lastmonth_pool(3)),
        patch("data.demo.load_week_slates", return_value=None),
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Rest of week", "page": "0"},
        )

    assert response.status_code == 200
    assert "Can&#39;t project the rest of the week" in response.text or "Can't project the rest of the week" in response.text
    assert "Last 30 days" in response.text


# ---------------------------------------------------------------------------
# TC12 — demo POST with period="Last 30 days": no Yahoo calls, no cache writes
# ---------------------------------------------------------------------------

def test_demo_waiver_post_lastmonth_no_yahoo_no_cache(ctx):
    _, client = ctx

    season_pool = _make_season_pool(5)
    lm_pool = _make_lastmonth_pool(5)

    with (
        patch("data.demo.load_season_pool", return_value=season_pool),
        patch("data.demo.load_lastmonth_pool", return_value=lm_pool),
        patch("data.demo.load_week_slates", return_value=_slates_for({"TOR": 3})),
        patch("web.routes.waiver.cache.upsert_lastmonth_cache") as mock_upsert,
        patch("web.routes.waiver.fetch_lastmonth_batch") as mock_fetch,
        patch("web.routes.waiver.get_current_matchup") as mock_matchup,
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Last 30 days", "page": "0"},
        )

    assert response.status_code == 200
    assert "<table" in response.text
    assert "Last 30 days" in response.text
    mock_upsert.assert_not_called()
    mock_fetch.assert_not_called()
    mock_matchup.assert_not_called()


def test_demo_waiver_post_lastmonth_shows_player_names(ctx):
    """Demo last-month rows carry stats only; names and positions come from the season pool."""
    _, client = ctx

    lm_pool = _make_lastmonth_pool(3).drop(columns=["team_abbr"])  # matches the demo snapshot shape

    with (
        patch("data.demo.load_season_pool", return_value=_make_season_pool(5)),
        patch("data.demo.load_lastmonth_pool", return_value=lm_pool),
        patch("data.demo.load_week_slates", return_value=_slates_for({"TOR": 3})),
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "positions": ["C"], "period": "Last 30 days", "page": "0"},
        )

    assert response.status_code == 200
    assert "Player 0" in response.text
    assert ">TOR<" in response.text
    assert "Player 4" not in response.text  # no last-month row → not listed


# ---------------------------------------------------------------------------
# TC13 — get_matchups returns None → games_remaining == 0, no 500
# ---------------------------------------------------------------------------

def test_waiver_post_lastmonth_matchups_none_no_500(ctx):
    conn, client = ctx
    _insert_session(conn)

    season_pool = _make_season_pool(5)
    lm_pool = _make_lastmonth_pool(5)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=season_pool),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.cache.is_lastmonth_stale", return_value=True),
        patch("web.routes.waiver.fetch_lastmonth_batch", return_value=lm_pool),
        patch("web.routes.waiver.cache.upsert_lastmonth_cache"),
        patch("web.routes.waiver.get_league_settings", side_effect=ValueError("no live week lookup in tests")),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Last 30 days", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    assert "<table" in response.text
    # No games_remaining column added; template renders — for missing values
    assert "Last 30 days" in response.text


# ---------------------------------------------------------------------------
# TC14 — get_current_matchup raises → games_remaining fallback, no 500
# ---------------------------------------------------------------------------

def test_waiver_post_lastmonth_matchup_raises_no_500(ctx):
    conn, client = ctx
    _insert_session(conn)

    season_pool = _make_season_pool(5)
    lm_pool = _make_lastmonth_pool(5)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=season_pool),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.cache.is_lastmonth_stale", return_value=True),
        patch("web.routes.waiver.fetch_lastmonth_batch", return_value=lm_pool),
        patch("web.routes.waiver.cache.upsert_lastmonth_cache"),
        patch("web.routes.waiver.get_league_settings", return_value={"current_week": 14, "start_week": 1, "end_week": 25}),
        patch("web.routes.waiver.get_current_matchup", side_effect=ValueError("API error")),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Last 30 days", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    assert "<table" in response.text
    assert "Last 30 days" in response.text


def test_waiver_post_nhl_schedule_failure_still_renders_table(ctx):
    """A network error from the NHL schedule API leaves the GR column empty, not a 500."""
    conn, client = ctx
    _insert_session(conn)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=_make_season_pool(5)),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver._current_week_dates", return_value=(date(2026, 3, 23), date(2026, 3, 29))),
        patch("web.routes.waiver.get_week_slates", side_effect=requests.ConnectionError("down")),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    assert "<table" in response.text


# ---------------------------------------------------------------------------
# TC15 — lm_pool empty after cache + fetch → fallback to season stats, no 500
# ---------------------------------------------------------------------------

def test_waiver_post_lastmonth_empty_lm_pool_falls_back_to_season(ctx):
    conn, client = ctx
    _insert_session(conn)

    season_pool = _make_season_pool(5)

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=season_pool),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.cache.is_lastmonth_stale", return_value=True),
        patch("web.routes.waiver.fetch_lastmonth_batch", return_value=pd.DataFrame()),
        patch("web.routes.waiver.get_league_settings", return_value={"current_week": 14, "start_week": 1, "end_week": 25}),
        patch("web.routes.waiver.get_current_matchup", return_value=_make_matchup_dict()),
        patch("web.routes.waiver.get_week_slates", return_value=_slates_for({"TOR": 2})),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Last 30 days", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    body = response.text
    assert "<table" in body
    # Fell back to season stats — season player names are present
    assert "Player 0" in body


# ---------------------------------------------------------------------------
# 032 — Multi-position filter
# ---------------------------------------------------------------------------

def _make_multi_position_pool() -> pd.DataFrame:
    """Pool spanning every position group, one player each (plus a dual C,LW).

    Goalie is given a Goals value so a D+G search can rank both groups on the
    same category (the ticket permits a fixture where D and G share the ranking
    stat, since analysis/waiver_ranking is out of scope here).
    """
    rows = [
        {"player_key": "nhl.p.1", "player_name": "Center One", "team_abbr": "TOR",
         "display_position": "C", "status": "", "Goals": 20.0, "Assists": 10.0},
        {"player_key": "nhl.p.2", "player_name": "Dual CenterWing", "team_abbr": "BOS",
         "display_position": "C,LW", "status": "", "Goals": 18.0, "Assists": 12.0},
        {"player_key": "nhl.p.3", "player_name": "Left Winger", "team_abbr": "MTL",
         "display_position": "LW", "status": "", "Goals": 15.0, "Assists": 8.0},
        {"player_key": "nhl.p.4", "player_name": "Right Winger", "team_abbr": "NYR",
         "display_position": "RW", "status": "", "Goals": 12.0, "Assists": 6.0},
        {"player_key": "nhl.p.5", "player_name": "Blue Liner", "team_abbr": "EDM",
         "display_position": "D", "status": "", "Goals": 8.0, "Assists": 20.0},
        {"player_key": "nhl.p.6", "player_name": "Net Minder", "team_abbr": "CGY",
         "display_position": "G", "status": "", "Goals": 5.0, "Assists": 2.0},
    ]
    return pd.DataFrame(rows)


# AC1 — GET /demo/waiver renders position checkboxes (not radios)
def test_demo_waiver_shell_renders_position_checkboxes(ctx):
    _, client = ctx

    with (
        patch("data.demo.get_matchups", return_value=_make_matchups_df()),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
    ):
        response = client.get("/demo/waiver")

    assert response.status_code == 200
    body = response.text
    for pos in ["C", "LW", "RW", "D"]:
        assert f'type="checkbox" name="positions" value="{pos}"' in body
    # Goalies are a group of their own (the Skaters/Goalies switch), not a position chip.
    assert 'name="positions" value="G"' not in body
    assert 'type="radio" name="group" value="P"' in body
    assert 'type="radio" name="group" value="G"' in body
    # Position inputs must be checkboxes, never radios.
    assert 'type="radio" name="positions"' not in body
    assert 'name="position"' not in body


# AC2 — positions=C + positions=LW → only C-or-LW-eligible players listed
def test_demo_waiver_post_c_lw_only_matching_positions(ctx):
    _, client = ctx

    with patch("data.demo.load_season_pool", return_value=_make_multi_position_pool()):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "positions": ["C", "LW"], "period": "Season", "page": "0"},
        )

    assert response.status_code == 200
    body = response.text
    # C, C/LW and LW players appear
    assert "Center One" in body
    assert "Dual CenterWing" in body
    assert "Left Winger" in body
    # RW-only, D-only and G-only players are excluded
    assert "Right Winger" not in body
    assert "Blue Liner" not in body
    assert "Net Minder" not in body


# AC3 — positions=D + positions=G while ranking skaters → only the D: goalies are
# never mixed into a skater ranking (G isn't a skater position, so it's ignored).
def test_demo_waiver_post_d_with_g_keeps_only_skaters(ctx):
    _, client = ctx

    with patch("data.demo.load_season_pool", return_value=_make_multi_position_pool()):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "positions": ["D", "G"], "period": "Season", "page": "0"},
        )

    assert response.status_code == 200
    body = response.text
    assert "Blue Liner" in body   # D-eligible
    assert "Net Minder" not in body   # a goalie, and the group is skaters
    # A non-selected position is excluded
    assert "Center One" not in body


# AC4 — no positions submitted → default "all positions" preserved
def test_demo_waiver_post_no_positions_spans_groups(ctx):
    _, client = ctx

    with patch("data.demo.load_season_pool", return_value=_make_multi_position_pool()):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
        )

    assert response.status_code == 200
    body = response.text
    # Every skater position is present; goalies are their own group
    assert "Center One" in body    # C
    assert "Right Winger" in body   # RW
    assert "Blue Liner" in body     # D
    assert "Net Minder" not in body     # G


# AC4 (explicit "All") — positions=All behaves the same as no filter
def test_demo_waiver_post_positions_all_spans_groups(ctx):
    _, client = ctx

    with patch("data.demo.load_season_pool", return_value=_make_multi_position_pool()):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "positions": ["All"], "period": "Season", "page": "0"},
        )

    assert response.status_code == 200
    body = response.text
    assert "Center One" in body    # C
    assert "Right Winger" in body   # RW
    assert "Blue Liner" in body     # D
    assert "Net Minder" not in body     # G


# Live branch — per-position fetch loop: fetch_season_pool once per selected position
def test_live_multi_position_fetches_each_position(ctx):
    conn, client = ctx
    _insert_session(conn)

    def fake_fetch(session, league_key, sort_id, id_to_name, position=None):
        return pd.DataFrame([{
            "player_key": f"nhl.p.{position}",
            "player_name": f"{position} Player",
            "team_abbr": "TOR",
            "display_position": position,
            "status": "",
            "Goals": 10.0,
            "Assists": 5.0,
        }])

    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", side_effect=fake_fetch) as mock_fetch,
        patch("web.routes.waiver.cache.write_player_pool"),
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "positions": ["C", "LW"], "period": "Season", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    # One fetch per selected position (single stat), each with its own position arg.
    assert mock_fetch.call_count == 2
    fetched_positions = {call.kwargs.get("position") for call in mock_fetch.call_args_list}
    assert fetched_positions == {"C", "LW"}
    # Both positions' players merged into the one table.
    assert "C Player" in response.text
    assert "LW Player" in response.text


# ---------------------------------------------------------------------------
# Redesign (docs/design-system.md): abbreviated headers, position blocks,
# rank shading and status tags in the results table
# ---------------------------------------------------------------------------

def test_demo_waiver_table_uses_design_system_markup(ctx):
    _, client = ctx

    pool_df = _make_season_pool(10)
    pool_df.loc[3, "status"] = "DTD"
    pool_df.loc[4, "status"] = "IR"
    pool_df.loc[5, "status"] = "IR-LT"
    pool_df.loc[6, "status"] = "O"

    with (
        patch("data.demo.load_season_pool", return_value=pool_df),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "0"},
        )

    html = response.text
    assert response.status_code == 200
    # Header shows the league abbreviation, full name kept as a tooltip.
    assert 'title="Goals">G</th>' in html
    # Rank 1 gets the accent position block; later ranks the plain one.
    assert '<span class="pos pos-top">1</span>' in html
    assert '<span class="pos">2</span>' in html
    # Player 0 has the most goals, so its Goals cell gets the top shade.
    assert '<td class="s4">10</td>' in html
    # Injury tags: DTD outlined; IR and IR-LT filled (IR-NR players are hidden).
    assert '<span class="tag tag-dtd" title="Day-to-day">DTD</span>' in html
    assert '<span class="tag tag-out" title="Injured reserve">IR</span>' in html
    assert '<span class="tag tag-out" title="Injured reserve, long-term">IR-LT</span>' in html


def test_demo_waiver_phone_layout_puts_every_stat_on_one_line(ctx):
    """Phones get layout B2: a name line, then one grid line holding every ranked stat."""
    _, client = ctx

    pool_df = _make_season_pool(5)
    pool_df.loc[0, "display_position"] = "C,LW"

    with (
        patch("data.demo.load_season_pool", return_value=pool_df),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals", "Assists"], "period": "Season", "page": "0"},
        )

    html = response.text
    assert response.status_code == 200
    # Desktop table is hidden on phones; the phone grid is hidden on desktop.
    assert 'class="hidden md:block overflow-x-auto"' in html
    assert 'class="md:hidden" style="--n: 2"' in html
    assert html.count('class="pg-row pv-tap"') == 5
    assert html.count('class="pg-cells"') == 5
    # Multi-position players get one chip per position, in both layouts.
    assert html.count('<span class="pchip pchip-C">C</span>') == 5 * 2
    assert html.count('<span class="pchip pchip-LW">LW</span>') == 2


def test_waiver_position_blocks_continue_across_pages(ctx):
    _, client = ctx

    with (
        patch("data.demo.load_season_pool", return_value=_make_season_pool(30)),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
    ):
        response = client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Season", "page": "1"},
        )

    assert response.status_code == 200
    assert f'<span class="pos">{PAGE_SIZE + 1}</span>' in response.text
    assert "pos-top" not in response.text


def test_waiver_page_follows_system_theme_and_loads_built_css(ctx):
    _, client = ctx

    with (
        patch("data.demo.get_matchups", return_value=None),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
    ):
        response = client.get("/demo/waiver")

    assert response.status_code == 200
    # Redesigned pages drop the pinned light theme that legacy pages keep.
    assert '<html lang="en" >' in response.text
    assert "/static/app.css?v=" in response.text
    assert client.get("/static/app.css").status_code == 200
