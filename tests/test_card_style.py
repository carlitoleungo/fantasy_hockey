"""
Hockey-card details from the 2026-12 cardboard reskin: EN/FR name bars with a "No." box on each
framed panel, and the double-ruled totals lines on the Projection page.

Reads the committed demo snapshot (demo/data/); no mocks, no network.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)
MY_KEY = "465.l.8977.t.8"


def test_waiver_panel_has_bilingual_card_bar_with_count():
    resp = client.post(
        "/demo/api/waiver/players",
        data={"stats": ["Goals", "Assists"], "period": "Last 30 days"},
    )
    assert resp.status_code == 200
    body = resp.text
    assert 'class="card-bar"' in body
    assert "Waiver Wire" in body
    assert 'lang="fr">/ Joueurs autonomes' in body
    assert 'class="card-bar-no">No. ' in body


def test_leaderboard_card_bar_shows_week():
    body = client.get("/demo/overview").text
    assert 'lang="fr">/ Classement' in body
    assert "No. Wk " in body


def test_projection_has_category_and_roster_totals():
    resp = client.get(f"/demo/projection/matchup?team_key={MY_KEY}")
    assert resp.status_code == 200
    body = resp.text
    assert 'lang="fr">/ Catégories' in body
    assert 'lang="fr">/ Patineurs' in body
    assert 'lang="fr">/ Gardiens' in body
    assert 'data-row="cats-won"' in body
    assert 'data-row="totals"' in body


def test_cats_won_row_matches_tally():
    body = client.get(f"/demo/projection/matchup?team_key={MY_KEY}").text
    row = body.split('data-row="cats-won"', 1)[1].split("</tr>", 1)[0]
    cells = [c.split("</td>", 1)[0].rsplit(">", 1)[-1] for c in row.split("<td")[1:]]
    # Demo week 14: AHO-V-O Crew projects to win 10 categories, lose 4, tie none.
    assert cells == ["Cats won", "10", "4", "0 tied"]
