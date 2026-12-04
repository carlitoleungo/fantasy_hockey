"""My season page: weekly history and trend maths, then the demo page. No network."""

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


def test_demo_page_has_kpis_chart_heat_grid_and_explainer():
    resp = client.get("/demo/season")
    assert resp.status_code == 200
    body = resp.text
    assert "My season" in body
    for label in ("Season rank", "All-play", "Last 4 wks"):
        assert label in body
    assert 'aria-label="Weekly rank' in body and "<path d=\"M" in body
    assert body.count('class="ms-rl"') == 1 + 14  # All + one row per category
    assert "schedule luck" in body
    assert 'href="/demo/season"' in body  # nav item


def test_live_route_requires_login():
    resp = TestClient(app, follow_redirects=False).get("/season")
    assert resp.status_code in (302, 303, 307, 401)
