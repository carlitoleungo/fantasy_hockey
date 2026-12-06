"""
Win chance on the Projection page: analysis/win_chance.py maths, then the demo page's
scoreboard, categories strip, range table and "show the working". No network.
"""

from __future__ import annotations

import re

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analysis.win_chance import (
    add_chances,
    category_chance,
    level,
    phi,
    week_chance,
    weekly_swing,
)
from web.main import app

client = TestClient(app)
MY_KEY = "465.l.8977.t.8"


def test_phi_is_the_normal_cdf():
    assert phi(0) == pytest.approx(0.5)
    assert phi(1.96) == pytest.approx(0.975, abs=1e-3)


def test_weekly_swing_pools_deviation_from_each_teams_mean():
    df = pd.DataFrame([
        {"team_key": "a", "team_name": "A", "week": 1, "games_played": 0, "Goals": 8.0},
        {"team_key": "a", "team_name": "A", "week": 2, "games_played": 0, "Goals": 12.0},
        {"team_key": "b", "team_name": "B", "week": 1, "games_played": 0, "Goals": 1.0},
        {"team_key": "b", "team_name": "B", "week": 2, "games_played": 0, "Goals": 5.0},
    ])
    # A: mean 10, devs +-2; B: mean 3, devs +-2. Pooled: sqrt(16 / 2) = 2.83.
    # The gap between A and B's means is not swing.
    assert weekly_swing(df, [1, 2])["Goals"] == pytest.approx(8 ** 0.5)


def test_category_chance_scales_with_days_left_and_flips_for_lower_is_better():
    full = category_chance(12, 10, swing=2, days_left=7)
    late = category_chance(12, 10, swing=2, days_left=1)
    assert 0.5 < full < late < 1  # same lead, fewer days to lose it
    assert category_chance(10, 10, 2, 7) == pytest.approx(0.5)
    assert category_chance(2.5, 3.0, 0.5, 7, lower_is_better=True) > 0.5
    assert category_chance(12, 10, 2, 0) == 1.0
    assert category_chance(10, 12, 2, 0) == 0.0
    assert category_chance(10, float("nan"), 2, 7) is None
    assert category_chance(10, 12, float("nan"), 7) is None


def test_week_chance_even_matchup_is_a_coin_flip():
    # Ties count half in each category chance, so the bar is half the categories:
    # an even 14-category matchup is 50 %, not ~39 % as with a 7.5 bar.
    assert week_chance([0.5] * 14) == pytest.approx(0.5)
    assert week_chance([0.5, 0.5]) == pytest.approx(0.5)
    assert week_chance([0.6, 0.5]) == pytest.approx(phi(0.1 / (0.24 + 0.25) ** 0.5))
    assert week_chance([1.0, 0.0]) == 0.5
    assert week_chance([0.99] * 14) > 0.99
    assert week_chance([0.5, None]) is None


@pytest.mark.parametrize("p,key", [
    (0.9, "safe"), (0.85, "safe"), (0.7, "likely"), (0.55, "protect"),
    (0.4, "chase"), (0.1, "long"), (None, None),
])
def test_levels(p, key):
    lv = level(p)
    assert (lv or {}).get("key") == key


def test_add_chances_annotates_rows():
    rows = [{"category": "Goals", "team_a": 12.0, "team_b": 10.0}]
    wc = add_chances(rows, {"Goals": 2.0}, 7)
    r = rows[0]
    assert r["chance"] == pytest.approx(phi(2 / (2 * 2 ** 0.5)))
    assert r["level"]["key"] == "likely"
    assert r["gap"]["lo"] < r["gap"]["mid"] < r["gap"]["hi"] and r["gap"]["mid"] > 50
    assert wc is not None


# --- demo page ------------------------------------------------------------------

def _page() -> str:
    resp = client.get(f"/demo/projection/matchup?team_key={MY_KEY}")
    assert resp.status_code == 200
    return resp.text


def test_scoreboard_shows_week_chance_and_days_left():
    body = _page()
    m = re.search(r'data-week-chance="(\d+)"', body)
    assert m and 0 < int(m.group(1)) < 100
    assert "Mon · 7 days left" in body
    assert "chance to win" in body


def test_category_table_highlights_targets_and_links_to_pickups():
    body = _page()
    assert 'aria-label="Your categories"' not in body  # merged into the table
    table = body[body.index('id="pj-categories"'):body.index('data-categories="skip"') if 'data-categories="skip"' in body else None]
    targets = re.findall(r'<tr data-category="([^"]+)" data-target', table)
    assert targets  # demo: weak season categories still in play this week
    assert table.count("pj-tgr") == len(targets)
    assert "Szn" not in table and "◀" not in table
    link = re.search(r'href="(/demo/waiver\?period=Rest\+of\+week[^"]*)"', table).group(1)
    for t in targets:
        assert "stats=" + t.replace(" ", "%20") in link.replace("&amp;", "&")


def test_range_table_rows_have_chance_and_working():
    body = _page()
    table = body[body.index('id="pj-categories"'):]
    sog = re.search(r'<tr data-category="Shots on Goal"[^>]*>(.*?)</tr>', table, re.S).group(1)
    assert re.search(r'class="pj-win">\d+%<', sog)
    assert 'class="pj-dot' in sog
    work = re.search(r'data-working="Shots on Goal">(.*?)</tr>', table, re.S).group(1)
    assert "Pace" in work and "× " in work and "to come" in work
    # rate stats have no working (they aren't sums of players)
    assert 'data-working="Goals Against Average"' not in table


def test_working_shows_likely_range_from_the_simulation():
    body = _page()
    table = body[body.index('id="pj-categories"'):]
    work = re.search(r'data-working="Shots on Goal">(.*?)</tr>', table, re.S).group(1)
    m = re.search(r'Likely range, 8 weeks in 10: you (\d+)–(\d+), them (\d+)–(\d+)\.', work)
    assert m and int(m.group(1)) < int(m.group(2)) and int(m.group(3)) < int(m.group(4))


def test_chances_shown_without_cached_weekly_totals():
    # The simulation needs no league swing, so chances show even before any week is cached.
    from unittest.mock import patch
    with patch("data.demo.get_matchups", return_value=None):
        body = _page()
    assert re.search(r'data-week-chance="\d+"', body)
    assert re.search(r'class="pj-win">\d+%<', body)
