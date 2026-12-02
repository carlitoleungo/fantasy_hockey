"""
Landing page and league picker redesign (docs/design-system.md).

The landing page shows a slice of the demo Waiver Wire; the league picker covers
one league, several, and none. Yahoo is never called: leagues are mocked and the
landing preview reads the static demo snapshot.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from data import leagues
from db.connection import db_dep
from tests.helpers import insert_session, make_db
from web.main import app
from web.routes.home import PREVIEW_ROWS, landing_preview

LEAGUE_A = {"league_key": "419.l.11111", "league_name": "Alpha League", "season": "2025",
            "num_teams": 12, "current_week": 9, "scoring_type": "head"}
LEAGUE_B = {"league_key": "419.l.22222", "league_name": "Beta League", "season": "2025",
            "num_teams": None, "current_week": None, "scoring_type": "head"}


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


def _get_home(client, conn, league_list, selected=None):
    insert_session(conn, "sid-test", selected)
    with (
        patch("web.routes.home.make_session", return_value=MagicMock()),
        patch("web.routes.home.get_user_hockey_leagues", return_value=league_list),
    ):
        return client.get("/", cookies={"session_id": "sid-test"})


# --- landing ---------------------------------------------------------------

def test_landing_preview_is_ranked_and_shaded_demo_data():
    preview = landing_preview()
    assert preview["stats"] == ["G", "A", "PPP"]
    assert len(preview["rows"]) == PREVIEW_ROWS
    assert preview["pool_size"] >= PREVIEW_ROWS
    for row in preview["rows"]:
        assert row["name"] and row["team"]
        assert len(row["cells"]) == 3
        assert all(0 <= level <= 4 for _, level in row["cells"])


def test_landing_renders_preview_without_yahoo_calls(ctx):
    _, client = ctx
    with patch("web.routes.home.make_session") as make_session:
        body = client.get("/").text
    make_session.assert_not_called()
    assert 'href="/auth/login"' in body and 'href="/demo/overview"' in body
    assert body.count('class="pos') >= PREVIEW_ROWS
    assert landing_preview()["rows"][0]["name"] in body
    for href in ("/demo/overview", "/demo/waiver", "/demo/projection"):
        assert f'href="{href}"' in body


def test_pages_follow_system_theme(ctx):
    _, client = ctx
    assert 'data-theme="light"' not in client.get("/").text


# --- league picker ---------------------------------------------------------

def test_league_rows_show_teams_and_week_with_dash_when_missing(ctx):
    conn, client = ctx
    body = _get_home(client, conn, [LEAGUE_A, LEAGUE_B]).text
    assert "12 teams · week 9" in body
    beta_row = body.split("Beta League", 1)[1].split("</li>", 1)[0]
    assert "—" in beta_row
    assert "2025–26 season" in body
    assert "none selected yet" in body


def test_single_league_gets_primary_open_button(ctx):
    conn, client = ctx
    body = _get_home(client, conn, [LEAGUE_A]).text
    row = body.split("Alpha League", 1)[1].split("</li>", 1)[0]
    assert "btn btn-primary" in row and "Open" in row
    assert 'value="419.l.11111"' in row


def test_no_leagues_offers_switch_account_and_demo(ctx):
    conn, client = ctx
    body = _get_home(client, conn, []).text
    assert "No active NHL leagues found for your account." in body
    assert 'href="/auth/logout"' in body
    assert 'href="/demo/overview"' in body


def test_league_chip_links_back_to_picker_when_signed_in(ctx):
    conn, client = ctx
    body = _get_home(client, conn, [LEAGUE_A], selected="419.l.11111").text
    header = body.split("<nav", 1)[0]
    assert 'href="/" title="Switch league"' in header


def test_demo_league_chip_is_not_a_link(ctx):
    _, client = ctx
    body = client.get("/demo/overview").text
    assert 'title="Switch league"' not in body


# --- parser ----------------------------------------------------------------

def _leagues_payload(extra: dict) -> dict:
    league = {"league_key": "k", "league_id": "1", "name": "L", "scoring_type": "head",
              "start_week": "1", "start_date": "2025-10-07", "end_date": "2026-04-05", **extra}
    return {"fantasy_content": {"users": {"user": {"games": {"game": {"leagues": {"league": league}}}}}}}


def test_get_leagues_reads_num_teams_and_current_week():
    with patch("data.leagues._get", return_value=_leagues_payload({"num_teams": "12", "current_week": "9"})):
        (league,) = leagues.get_leagues(MagicMock(), "465")
    assert league["num_teams"] == 12 and league["current_week"] == 9


def test_get_leagues_missing_num_teams_is_none():
    with patch("data.leagues._get", return_value=_leagues_payload({})):
        (league,) = leagues.get_leagues(MagicMock(), "465")
    assert league["num_teams"] is None and league["current_week"] is None
