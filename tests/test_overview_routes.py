"""
Tests for GET /overview and GET /overview/table (ticket 015).

Uses an in-memory SQLite DB injected via dependency override on db_dep.
get_user_hockey_leagues, make_session, and get_matchups are mocked so no
live Yahoo API calls are made.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from fastapi.testclient import TestClient

from db.connection import db_dep
from tests.helpers import insert_session, make_db
from web.main import app


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _insert_session(conn, session_id="sid-test", league_key=None):
    insert_session(conn, session_id, league_key)


def _make_matchups_df() -> pd.DataFrame:
    """3 teams × 2 weeks × 3 stats fixture."""
    rows = []
    teams = [
        ("t1", "Alpha"),
        ("t2", "Beta"),
        ("t3", "Gamma"),
    ]
    stat_values = {
        # week 1: Alpha best Goals, Beta best Assists, Gamma best Shots
        1: {
            "Alpha": {"Goals": 10.0, "Assists": 5.0, "Shots": 30.0},
            "Beta":  {"Goals": 7.0,  "Assists": 9.0, "Shots": 25.0},
            "Gamma": {"Goals": 5.0,  "Assists": 6.0, "Shots": 35.0},
        },
        # week 2: clear winner across all stats
        2: {
            "Alpha": {"Goals": 8.0, "Assists": 8.0, "Shots": 28.0},
            "Beta":  {"Goals": 5.0, "Assists": 4.0, "Shots": 22.0},
            "Gamma": {"Goals": 3.0, "Assists": 3.0, "Shots": 18.0},
        },
    }
    for week, team_stats in stat_values.items():
        for key, name in teams:
            row = {
                "team_key": key,
                "team_name": name,
                "week": week,
                "games_played": 7,
            }
            row.update(team_stats[name])
            rows.append(row)
    return pd.DataFrame(rows)


LEAGUE_A = {"league_key": "419.l.11111", "league_name": "Alpha League", "season": "2025"}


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
# TC1 — GET /overview with selected league and matchups data returns 200
# ---------------------------------------------------------------------------

def test_overview_returns_200_with_leaderboard(ctx):
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")
    df = _make_matchups_df()

    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value=LEAGUE_A["league_name"]),
        patch("web.routes.overview.get_matchups", return_value=df),
    ):
        response = client.get("/overview?view=week", cookies={"session_id": "sid-test"})

    assert response.status_code == 200
    body = response.text
    assert "Alpha" in body
    assert "Beta" in body
    assert "Gamma" in body
    # Column headers show the short label with the full Yahoo name on hover
    assert 'title="Goals">G<' in body
    assert 'title="Assists">A<' in body
    assert "Shots" in body
    assert ">Avg<" in body


# ---------------------------------------------------------------------------
# TC2 — GET /overview/table returns a fragment (no <html> wrapper)
# ---------------------------------------------------------------------------

def test_overview_table_returns_fragment(ctx):
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")
    df = _make_matchups_df()

    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value=LEAGUE_A["league_name"]),
        patch("web.routes.overview.get_matchups", return_value=df),
    ):
        response = client.get(
            "/overview/table?week=1",
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    body = response.text
    assert "<html" not in body
    assert "<table" in body


def test_overview_table_reads_cache_without_calling_yahoo(ctx):
    """Switching weeks follows a full page load that refreshed the cache, so the
    fragment reads the cache and makes no Yahoo call."""
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")

    with (
        patch("web.routes.overview.get_cached_matchups", return_value=_make_matchups_df()),
        patch("web.routes.overview.get_matchups") as mock_fetch,
        patch("web.routes.overview.make_session") as mock_session,
    ):
        response = client.get("/overview/table?week=1", cookies={"session_id": "sid-test"})

    assert response.status_code == 200
    assert "<table" in response.text
    mock_fetch.assert_not_called()
    mock_session.assert_not_called()


# ---------------------------------------------------------------------------
# TC3 — Fragment shades cells by rank (s4 = best) and shows the legend
# ---------------------------------------------------------------------------

def test_overview_table_has_color_classes(ctx):
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")
    df = _make_matchups_df()

    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value=LEAGUE_A["league_name"]),
        patch("web.routes.overview.get_matchups", return_value=df),
    ):
        response = client.get(
            "/overview/table?week=1",
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    body = response.text
    assert 'class="s4"' in body
    assert 'class="legend"' not in body  # no shading legends (declutter audit)
    assert "bg-green-100" not in body and "bg-red-100" not in body


# ---------------------------------------------------------------------------
# TC4 — GET /overview with NULL league_key → 302 to /
# ---------------------------------------------------------------------------

def test_overview_no_league_redirects_to_home(ctx):
    conn, client = ctx
    _insert_session(conn)  # no league_key

    response = client.get("/overview", cookies={"session_id": "sid-test"})

    assert response.status_code == 302
    assert response.headers["location"] == "/"


# ---------------------------------------------------------------------------
# TC5 — GET /overview with no session cookie → 302 to /auth/login
# ---------------------------------------------------------------------------

def test_overview_no_cookie_redirects_to_login(ctx):
    _, client = ctx
    response = client.get("/overview")
    assert response.status_code == 302
    assert response.headers["location"] == "/auth/login"


# ---------------------------------------------------------------------------
# TC6 — GET /overview when get_matchups returns None → renders empty state
# ---------------------------------------------------------------------------

def test_overview_empty_matchups_renders_shell(ctx):
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")

    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value=LEAGUE_A["league_name"]),
        patch("web.routes.overview.get_matchups", return_value=None),
    ):
        response = client.get("/overview", cookies={"session_id": "sid-test"})

    assert response.status_code == 200
    assert "season starts" in response.text or "No matchup data" in response.text


# ---------------------------------------------------------------------------
# TC7 — Ticket 025: authenticated /overview "Compare two teams" link points at
#       the authenticated head-to-head route, not the demo one
# ---------------------------------------------------------------------------

def test_overview_compare_link_targets_authenticated_route(ctx):
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")
    df = _make_matchups_df()

    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value=LEAGUE_A["league_name"]),
        patch("web.routes.overview.get_matchups", return_value=df),
    ):
        response = client.get("/overview", cookies={"session_id": "sid-test"})

    body = response.text
    assert 'href="/overview/head-to-head"' in body
    assert 'href="/demo/overview/head-to-head"' not in body


# ---------------------------------------------------------------------------
# TC8 — Ticket 025: authenticated /overview/head-to-head "Back to Leaderboard"
#       link points at the authenticated overview route, not the demo one
# ---------------------------------------------------------------------------

def test_head_to_head_back_link_targets_authenticated_route(ctx):
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")
    df = _make_matchups_df()

    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value=LEAGUE_A["league_name"]),
        patch("web.routes.overview.get_matchups", return_value=df),
    ):
        response = client.get(
            "/overview/head-to-head", cookies={"session_id": "sid-test"}
        )

    body = response.text
    # Scope to the "Back to Leaderboard" anchor — base.html's nav also links
    # to /overview, so a bare href="/overview" substring is ambiguous.
    back_link = (
        'href="/overview" class="back-link">← Leaderboard'

    )
    demo_back_link = (
        'href="/demo/overview" class="back-link">← Leaderboard'

    )
    assert back_link in body
    assert demo_back_link not in body


# ---------------------------------------------------------------------------
# TC9 — /overview passes shell_context() (since 036b), so an authenticated
# request renders base.html's explicit is_authenticated=True nav
# ---------------------------------------------------------------------------

def test_overview_renders_authenticated_nav(ctx):
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")
    df = _make_matchups_df()

    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value=LEAGUE_A["league_name"]),
        patch("web.routes.overview.get_matchups", return_value=df),
    ):
        response = client.get("/overview", cookies={"session_id": "sid-test"})

    assert response.status_code == 200
    nav = response.text.split("<nav", 1)[1].split("</nav>", 1)[0]
    positions = [nav.index(f'href="/{p}"') for p in ("overview", "waiver", "projection")]
    assert positions == sorted(positions)
    assert 'href="/auth/logout"' in nav
    assert 'href="/auth/login"' not in nav


def test_week_with_no_games_shows_empty_state_not_zero_rows(ctx):
    conn, client = ctx
    _insert_session(conn, league_key="419.l.11111")
    df = _make_matchups_df()
    stats = ["Goals", "Assists", "Shots"]
    df.loc[df["week"] == 2, stats] = 0.0

    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value=LEAGUE_A["league_name"]),
        patch("web.routes.overview.get_matchups", return_value=df),
    ):
        response = client.get("/overview?view=week", cookies={"session_id": "sid-test"})

    assert response.status_code == 200
    assert "No games played in week 2 yet." in response.text
    assert "dt-lb" not in response.text  # no leaderboard table of zeros
