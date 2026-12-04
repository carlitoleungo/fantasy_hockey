"""
The signed-in user's own team is marked across pages: a "You" row on the
Leaderboard, the default Team A on Head-to-Head, and the default team on the
Projection page. Demo pages do the same for the demo's "my team".
"""

from __future__ import annotations

import re
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from data import leagues
from db.connection import db_dep
from tests.helpers import insert_session, make_db
from tests.test_overview_routes import _make_matchups_df
from web.main import app
from web.middleware.session import CurrentUser
from web.routes import common

LEAGUE_KEY = "419.l.11111"
SESSION = MagicMock()


@pytest.fixture()
def ctx():
    conn = make_db()

    def override_db():
        yield conn

    app.dependency_overrides[db_dep] = override_db
    client = TestClient(app, follow_redirects=False)
    insert_session(conn, "sid-test", LEAGUE_KEY)
    yield client
    app.dependency_overrides.clear()
    conn.close()


def _user() -> CurrentUser:
    return CurrentUser(session_id="sid-test", access_token="acc", expires_at=0)


# ---------------------------------------------------------------------------
# data.leagues.get_my_team_keys
# ---------------------------------------------------------------------------

def _users_teams(games) -> dict:
    return {"fantasy_content": {"users": {"user": {"games": {"game": games}}}}}


def test_get_my_team_keys_maps_league_to_team_across_seasons():
    response = _users_teams([
        {"game_key": "465", "teams": {"team": {"team_key": "465.l.8977.t.8"}}},
        {"game_key": "477", "teams": {"team": [
            {"team_key": "477.l.55907.t.3"},
            {"team_key": "477.l.12345.t.10"},
        ]}},
    ])
    with patch("data.leagues._get", return_value=response) as mock_get:
        result = leagues.get_my_team_keys(SESSION)

    assert result == {
        "465.l.8977": "465.l.8977.t.8",
        "477.l.55907": "477.l.55907.t.3",
        "477.l.12345": "477.l.12345.t.10",
    }
    assert "game_codes=nhl/teams" in mock_get.call_args.args[1]


def test_get_my_team_keys_single_game_and_no_games():
    single = _users_teams({"game_key": "477", "teams": {"team": {"team_key": "477.l.1.t.2"}}})
    with patch("data.leagues._get", return_value=single):
        assert leagues.get_my_team_keys(SESSION) == {"477.l.1": "477.l.1.t.2"}

    none = {"fantasy_content": {"users": {"user": {"games": None}}}}
    with patch("data.leagues._get", return_value=none):
        assert leagues.get_my_team_keys(SESSION) == {}


# ---------------------------------------------------------------------------
# web.routes.common.my_team_key memo
# ---------------------------------------------------------------------------

def test_my_team_key_fetches_once_per_session():
    with (
        patch("web.routes.common.make_session"),
        patch("web.routes.common.get_my_team_keys", return_value={LEAGUE_KEY: "t2"}) as mock_fetch,
    ):
        assert common.my_team_key(_user(), LEAGUE_KEY) == "t2"
        assert common.my_team_key(_user(), LEAGUE_KEY) == "t2"

    mock_fetch.assert_called_once()


def test_my_team_key_remembers_a_league_without_a_team():
    with (
        patch("web.routes.common.make_session"),
        patch("web.routes.common.get_my_team_keys", return_value={}) as mock_fetch,
    ):
        assert common.my_team_key(_user(), "other.l.1") is None
        assert common.my_team_key(_user(), "other.l.1") is None

    mock_fetch.assert_called_once()


def test_team_name_for_key_uses_latest_week_name():
    df = _make_matchups_df()
    df.loc[(df["team_key"] == "t2") & (df["week"] == 2), "team_name"] = "Beta Renamed"
    assert common.team_name_for_key(df, "t2") == "Beta Renamed"
    assert common.team_name_for_key(df, "missing") is None
    assert common.team_name_for_key(None, "t2") is None


# ---------------------------------------------------------------------------
# Leaderboard and Head-to-Head
# ---------------------------------------------------------------------------

def _get_overview(client, path):
    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value="Alpha League"),
        patch("web.routes.overview.get_matchups", return_value=_make_matchups_df()),
        patch("web.routes.overview.get_cached_matchups", return_value=_make_matchups_df()),
        patch("web.routes.common.get_my_team_keys", return_value={LEAGUE_KEY: "t2"}),
    ):
        return client.get(path, cookies={"session_id": "sid-test"})


def _me_rows(html: str) -> list[str]:
    return re.findall(r'<tr class="me">.*?</tr>', html, flags=re.S)


def test_leaderboard_marks_my_row(ctx):
    response = _get_overview(ctx, "/overview")

    rows = _me_rows(response.text)
    assert len(rows) == 1
    assert "Beta" in rows[0] and "You" in rows[0]
    assert 'class="pg-row me"' in response.text


def test_leaderboard_week_fragment_marks_my_row(ctx):
    response = _get_overview(ctx, "/overview/table?week=1")

    rows = _me_rows(response.text)
    assert len(rows) == 1 and "Beta" in rows[0]


def test_leaderboard_without_my_team_marks_nothing(ctx):
    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_league_name", return_value="Alpha League"),
        patch("web.routes.overview.get_matchups", return_value=_make_matchups_df()),
    ):
        response = ctx.get("/overview", cookies={"session_id": "sid-test"})

    assert _me_rows(response.text) == []
    assert "tag-you" not in response.text


def test_head_to_head_defaults_team_a_to_my_team(ctx):
    response = _get_overview(ctx, "/overview/head-to-head")

    team_a = re.search(r'id="h2h-team-a".*?</select>', response.text, flags=re.S).group(0)
    team_b = re.search(r'id="h2h-team-b".*?</select>', response.text, flags=re.S).group(0)
    assert re.search(r'value="Beta"\s+selected', team_a)
    assert re.search(r'value="Alpha"\s+selected', team_b)


# ---------------------------------------------------------------------------
# Projection
# ---------------------------------------------------------------------------

TEAMS = [
    {"team_key": "t1", "team_id": "1", "team_name": "Alpha", "manager_name": "A"},
    {"team_key": "t2", "team_id": "2", "team_name": "Beta", "manager_name": "B"},
]


def test_projection_defaults_to_my_team(ctx):
    with (
        patch("web.routes.projection.make_session", return_value=MagicMock()),
        patch("web.routes.projection.get_league_name", return_value="Alpha League"),
        patch("web.routes.projection.get_teams", return_value=TEAMS),
        patch("web.routes.common.get_my_team_keys", return_value={LEAGUE_KEY: "t2"}),
    ):
        response = ctx.get("/projection", cookies={"session_id": "sid-test"})

    assert re.search(r'value="t2"\s+selected>Beta \(you\)', response.text)
    assert "team_key=t2" in response.text


# ---------------------------------------------------------------------------
# Demo parity
# ---------------------------------------------------------------------------

def test_demo_leaderboard_marks_demo_team(ctx):
    response = ctx.get("/demo/overview")
    rows = _me_rows(response.text)
    assert len(rows) == 1 and "AHO-V-O Crew" in rows[0]


def test_demo_projection_defaults_to_demo_team(ctx):
    response = ctx.get("/demo/projection")
    assert "(you)" in response.text
