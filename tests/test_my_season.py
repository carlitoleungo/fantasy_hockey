"""My season (on the Overview Season view since 2026-12-05): weekly history and trend
maths, then the demo Overview. No network."""

from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from analysis.season import trend, weekly_history
from web.main import app
from web.routes.season import rank_chart

client = TestClient(app)


def _league() -> pd.DataFrame:
    rows = [("A", 1, 10, 2.0), ("B", 1, 8, 2.5), ("C", 1, 5, 3.0),
            ("A", 2, 9, 3.0), ("B", 2, 7, 2.0), ("C", 2, 12, 1.5),
            ("A", 3, 0, 0.0), ("B", 3, 0, 0.0), ("C", 3, 0, 0.0)]
    return pd.DataFrame([
        {"team_key": t, "team_name": t, "week": w, "games_played": 0,
         "Goals": g, "Goals Against Average": gaa} for t, w, g, gaa in rows
    ])


def test_weekly_history_ranks_each_completed_week():
    h = weekly_history(_league(), "A")
    assert [x["week"] for x in h] == [1, 2]  # week 3 is in progress
    assert h[0] == {"week": 1, "position": 1, "ranks": {"Goals": 1, "Goals Against Average": 1}}
    # week 2: A goals 2nd, GAA 3rd -> avg 2.5; B (3, 2) 2.5; C (1, 1) 1 -> A ties B for 2nd
    assert h[1]["position"] == 2


def test_trend_compares_last_four_with_before():
    assert trend([8, 8, 8, 8, 2, 2, 2, 2]) == 1     # ranks fell = better
    assert trend([2, 2, 2, 2, 8, 8, 8, 8]) == -1
    assert trend([5, 5, 5, 5, 5, 6]) == 0           # under 0.75 places
    assert trend([1, 2, 3]) == 0                    # too short


def test_rank_chart_puts_rank_one_at_the_top():
    c = rank_chart([1, 12], [1, 2], 12, 1000, 190)
    first, last = c["points"]
    assert first["y"] < last["y"] and last["last"]
    assert c["path"].startswith("M")


def test_overview_season_view_shows_weekly_rank_and_heat_grid():
    body = client.get("/demo/overview").text
    assert 'id="my-season"' in body
    assert 'aria-label="Your weekly rank' in body and '<path d="M' in body
    assert body.count('class="ms-rl"') == 14  # one row per category (the hero already shows All)
    assert 'href="/demo/season"' not in body  # no separate nav item any more


def test_week_view_has_no_my_season_sections():
    assert 'id="my-season"' not in client.get("/demo/overview?view=week").text


def test_old_season_urls_redirect_to_overview():
    c = TestClient(app, follow_redirects=False)
    assert c.get("/demo/season").headers["location"] == "/demo/overview#my-season"
    assert c.get("/season").headers["location"] == "/overview#my-season"
