"""Compare sheet on the Overview (replaced the Head-to-Head page, 2026-12-05).

GET /overview/compare and /demo/overview/compare return the sheet fragment: both teams
pickable, quick ranges (Season / Last 4 / This week) and any From / To. The old
Head-to-Head URLs redirect to the Overview. No live Yahoo calls: matchups are patched.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from db.connection import db_dep
from tests.helpers import insert_session, make_db
from web.main import app


def _make_matchups_df() -> pd.DataFrame:
    """3 teams × 5 weeks × 2 stats."""
    goals = {"Alpha": [10, 8, 6, 7, 9], "Beta": [7, 5, 9, 8, 4], "Gamma": [5, 3, 4, 6, 2]}
    assists = {"Alpha": [5, 8, 7, 6, 6], "Beta": [9, 4, 6, 6, 8], "Gamma": [6, 3, 2, 5, 4]}
    rows = []
    for week in range(1, 6):
        for key, name in [("t1", "Alpha"), ("t2", "Beta"), ("t3", "Gamma")]:
            rows.append({"team_key": key, "team_name": name, "week": week, "games_played": 7,
                         "Goals": float(goals[name][week - 1]), "Assists": float(assists[name][week - 1])})
    return pd.DataFrame(rows)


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


def _get(ctx, url):
    conn, client = ctx
    insert_session(conn, "sid-cmp", "419.l.11111")
    df = _make_matchups_df()
    with (
        patch("web.routes.overview.make_session", return_value=MagicMock()),
        patch("web.routes.overview.get_cached_matchups", return_value=df),
        patch("web.routes.overview.get_matchups", return_value=df),
    ):
        return client.get(url, cookies={"session_id": "sid-cmp"})


def test_compare_returns_sheet_fragment_with_every_option(ctx):
    r = _get(ctx, "/overview/compare?team_b=Beta")
    assert r.status_code == 200
    body = r.text
    assert "<html" not in body and 'data-testid="compare-sheet"' in body
    assert 'name="team_a"' in body and 'name="team_b"' in body
    assert '<option value="Beta" selected>' in body
    for key in ("season", "last4", "week"):
        assert f'name="range" value="{key}"' in body
    assert 'name="from_week"' in body and 'name="to_week"' in body
    assert 'hx-get="/overview/compare"' in body


def test_compare_highlights_the_winner_with_one_decimal(ctx):
    # Weeks 1-3 custom range: Alpha goals (10+8+6)/3 = 8.0, Beta 7.0.
    body = _get(ctx, "/overview/compare?team_a=Alpha&team_b=Beta&range=custom&from_week=1&to_week=3").text
    assert '<td class="win s3">8.0</td>' in body
    assert "<td class=\"\">7.0</td>" in body
    assert "◀" not in body and "▶" not in body


def test_compare_quick_range_this_week(ctx):
    body = _get(ctx, "/overview/compare?team_a=Alpha&team_b=Beta&range=week").text
    assert "week 5" in body
    assert 'name="range" value="week" class="sr-only peer" checked' in body


def test_compare_swaps_an_inverted_custom_range(ctx):
    body = _get(ctx, "/overview/compare?team_a=Alpha&team_b=Gamma&from_week=4&to_week=2").text
    assert "weeks 2–4" in body


def test_compare_never_pits_a_team_against_itself(ctx):
    body = _get(ctx, "/overview/compare?team_a=Alpha&team_b=Alpha").text
    assert '<option value="Alpha" selected>' in body
    assert body.count(" selected>") >= 2
    assert '<option value="Beta" selected>' in body


def test_compare_without_league_redirects_home(ctx):
    conn, client = ctx
    insert_session(conn, "sid-none", None)
    r = client.get("/overview/compare?team_b=Beta", cookies={"session_id": "sid-none"})
    assert r.status_code == 302 and r.headers["location"] == "/"


def test_old_head_to_head_page_redirects_to_overview(ctx):
    r = _get(ctx, "/overview/head-to-head")
    assert r.status_code == 302 and r.headers["location"] == "/overview"


def test_demo_compare_and_redirect():
    client = TestClient(app, follow_redirects=False)
    with patch("web.routes.overview.get_matchups") as live:
        r = client.get("/demo/overview/compare?team_b=Dixon Dynasty")
        assert r.status_code == 200
        assert 'data-testid="compare-sheet"' in r.text
        assert 'hx-get="/demo/overview/compare"' in r.text
        assert "AHO-V-O Crew (you)" in r.text
        live.assert_not_called()
    r = client.get("/demo/overview/head-to-head")
    assert r.status_code == 302 and r.headers["location"] == "/demo/overview"


def test_demo_leaderboard_rows_open_the_compare_sheet():
    body = TestClient(app).get("/demo/overview").text
    assert 'id="cmp-body"' in body
    assert 'hx-get="/demo/overview/compare"' in body
    assert "Head-to-Head →" not in body
