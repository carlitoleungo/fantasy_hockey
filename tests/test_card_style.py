"""
Hockey-card details from the 2026-12 cardboard reskin: name bars with a "No." box on each
framed panel, and the double-ruled totals lines on the Projection page.

Reads the committed demo snapshot (demo/data/); no mocks, no network.
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)
MY_KEY = "465.l.8977.t.8"


def test_waiver_panel_has_card_bar_with_count():
    resp = client.post(
        "/demo/api/waiver/players",
        data={"stats": ["Goals", "Assists"], "period": "Last 30 days"},
    )
    assert resp.status_code == 200
    body = resp.text
    assert 'class="card-bar"' in body
    assert "Waiver Wire" in body
    assert 'lang="fr"' not in body
    assert 'class="card-bar-no">No. ' in body


def test_leaderboard_card_bar_shows_week():
    body = client.get("/demo/overview?view=week").text
    assert "Classement" not in body
    assert "Leaderboard · Week " in body


def test_projection_has_category_and_roster_totals():
    resp = client.get(f"/demo/projection/matchup?team_key={MY_KEY}")
    assert resp.status_code == 200
    body = resp.text
    assert 'lang="fr"' not in body
    assert "Skaters" in body and "Goalies" in body
    assert 'data-side="me"' in body and 'data-side="opp"' in body
    assert 'data-row="totals"' in body


def test_scoreboard_matches_tally():
    body = client.get(f"/demo/projection/matchup?team_key={MY_KEY}").text
    # Demo week 14: AHO-V-O Crew projects to win 10 categories, lose 4, tie none
    # (goalies projected by start share since the 2026-12-05 backtest fixes; Jack
    # McBain sits healthy in IR+ since 2026-12-05, so he scores nothing).
    assert re.search(r'data-side="me">10<', body)
    assert re.search(r'data-side="opp">4<', body)
    assert " tied<" not in body
