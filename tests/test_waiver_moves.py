"""
Waiver Wire move icons: a cell gets the level icon when adding the player lifts that
category a level this week. Only while the Moves switch is on, only for Rest of week,
and the live week projection is cached for 10 minutes. No network.
"""

from __future__ import annotations

import re
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from analysis.win_chance import MOVE_MIN_GAIN, category_chance, move_level
from web.main import app
from web.routes import waiver as waiver_routes

client = TestClient(app)
ROW_STATS = ["Shots on Goal", "Blocks", "Hits", "Powerplay Points"]


def _post(**extra):
    data = {"stats": ROW_STATS, "period": "Rest of week", "positions": ["All"], **extra}
    resp = client.post("/demo/api/waiver/players", data=data)
    assert resp.status_code == 200
    return resp.text


def test_move_level_needs_a_level_up_from_protect_or_below():
    # 10 vs 10 is a coin flip (protect); +8 with swing 4 over a full week -> likely
    lv = move_level(10, 10, 8, swing=4, days_left=7)
    assert lv and lv["key"] in ("likely", "safe")
    # already likely: no icon even if it improves
    assert move_level(14, 10, 8, swing=4, days_left=7) is None
    # tiny add: below the minimum gain
    p0 = category_chance(10, 10, 4, 7)
    assert category_chance(10.1, 10, 4, 7) - p0 < MOVE_MIN_GAIN
    assert move_level(10, 10, 0.1, swing=4, days_left=7) is None
    # lower-is-better rates never move; nothing to add never moves
    assert move_level(3.0, 2.5, 1, swing=1, days_left=7, lower_is_better=True) is None
    assert move_level(10, 10, 0, swing=4, days_left=7) is None


def test_moves_off_shows_no_icons():
    assert "wv-mv" not in _post()


def test_moves_on_marks_cells_in_rest_of_week():
    body = _post(moves="1")
    assert body.count('class="lv lv-') > 0
    assert 'data-testid="week-impact-legend"' in body
    assert "adding him lifts that category" in body


def test_week_impact_says_so_when_no_pickup_lifts_anything():
    with patch.object(waiver_routes, "_page_moves", return_value={}):
        body = _post(moves="1")
    assert 'data-testid="week-impact-legend"' in body
    assert "no one on this page lifts" in body


def test_moves_on_other_periods_asks_for_rest_of_week():
    body = _post(moves="1", period="Season")
    assert "wv-mv" not in body
    assert "Week impact works on <b>Rest of week</b>" in body


def test_switch_is_in_the_form_and_off_by_default():
    page = client.get("/demo/waiver").text
    assert re.search(r'<input type="checkbox" name="moves" value="1" class="sr-only peer"\s', page)
    assert not re.search(r'name="moves"[^>]*\schecked[\s>]', page)
    assert "Week impact" in page


def test_switching_week_impact_on_also_picks_rest_of_week():
    tag = re.search(r'<input type="checkbox" name="moves"[^>]*>', client.get("/demo/waiver").text).group(0)
    assert "Rest of week" in tag and "r.checked=true" in tag


def test_waiver_tab_title_is_plain_text():
    page = client.get("/demo/waiver").text
    title = re.search(r"<title>(.*?)</title>", page, re.S).group(1)
    assert title == "Waiver Wire"


def test_live_week_projection_is_cached_for_ten_minutes():
    waiver_routes._week_projection_cache.clear()
    with patch.object(waiver_routes, "_live_matchup_inputs", return_value={"has_matchup": False}) as fetch:
        assert waiver_routes._cached_week_projection(None, "L", "T") is None
        assert waiver_routes._cached_week_projection(None, "L", "T") is None
        assert fetch.call_count == 1
        with patch.object(waiver_routes.time, "time", return_value=10**12):
            waiver_routes._cached_week_projection(None, "L", "T")
        assert fetch.call_count == 2
    waiver_routes._week_projection_cache.clear()


@pytest.mark.parametrize("period", ["Season", "Last 30 days"])
def test_projection_is_not_fetched_unless_needed(period):
    with patch.object(waiver_routes, "week_projection") as wp:
        _post(moves="1", period=period)
        _post(period="Rest of week")
    wp.assert_not_called()
