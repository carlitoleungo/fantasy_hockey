"""
Add/drop preview on the Waiver Wire: tapping a player opens a sheet with this week's
projected totals and win chances before and after swapping him for someone on my
roster. Pure functions plus the demo routes, and the live route with every Yahoo
call patched. No network.
"""

from __future__ import annotations

import re
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from analysis.add_drop import drop_candidates, swap_preview
from web.main import app
from web.routes import waiver as waiver_routes

client = TestClient(app)

CATS = [{"stat_id": 1, "stat_name": "Goals", "is_enabled": True},
        {"stat_id": 2, "stat_name": "Hits", "is_enabled": True}]
ROSTER = [
    {"player_key": "a", "player_name": "Keeper", "team_abbr": "TOR", "status": ""},
    {"player_key": "b", "player_name": "Dud", "team_abbr": "TOR", "status": ""},
]
LM = {"a": {"games_played": 10, "Goals": 10.0, "Hits": 10.0},
      "b": {"games_played": 10, "Goals": 0.0, "Hits": 0.0}}
ADD = {"player_key": "x", "player_name": "Pickup", "team_abbr": "EDM", "status": ""}
ADD_LM = {"games_played": 10, "Goals": 5.0, "Hits": 30.0}


def _kw(**over):
    kw = dict(
        my_current={"Goals": 4.0, "Hits": 20.0},
        theirs={"Goals": 7.0, "Hits": 26.0},
        lastmonth_stats=LM,
        games_remaining={"TOR": 2, "EDM": 3},
        stat_categories=CATS,
        swing={"Goals": 3.0, "Hits": 8.0},
        days=4,
        lower=frozenset(),
        add=ADD,
        add_lastmonth=ADD_LM,
    )
    kw.update(over)
    return kw


def test_swap_adds_his_games_and_keeps_what_the_drop_banked():
    res = swap_preview(my_roster=ROSTER, drop_key="b", **_kw())
    goals = next(r for r in res["rows"] if r["stat"] == "Goals")
    hits = next(r for r in res["rows"] if r["stat"] == "Hits")
    # before: 4 banked + Keeper 1/game x 2; after: + Pickup 0.5/game x 3
    assert goals["before"] == 6.0 and goals["after"] == 7.5
    assert hits["before"] == 22.0 and hits["after"] == 31.0
    assert res["week_after"] > res["week_before"]
    assert hits["chance_after"] > hits["chance_before"]


def test_dropping_a_contributor_costs_his_games():
    res = swap_preview(my_roster=ROSTER, drop_key="a", **_kw())
    goals = next(r for r in res["rows"] if r["stat"] == "Goals")
    assert goals["after"] == 4.0 + 1.5  # Keeper's 2 goals gone, Pickup's 1.5 in


def test_drop_candidates_put_the_best_swap_first():
    cands = drop_candidates(ROSTER, **_kw())
    assert [c["player_key"] for c in cands] == ["b", "a"]
    assert cands[0]["week_after"] >= cands[1]["week_after"]


def _demo_row():
    body = client.post("/demo/api/waiver/players",
                       data={"stats": ["Goals", "Hits"], "period": "Rest of week", "positions": ["All"]}).text
    vals = re.search(r"""<tr class="pv-tap"[^>]*hx-vals='([^']*)'""", body)
    assert vals, "rows should open the preview"
    return body, vals.group(1)


def test_rows_open_the_preview_on_phone_and_desktop():
    body, _ = _demo_row()
    assert 'hx-get="/demo/api/waiver/preview"' in body
    assert re.search(r'<div class="pg-row pv-tap"[^>]*hx-target="#pv-body"', body)
    page = client.get("/demo/waiver").text
    assert 'id="pv-body"' in page and 'class="pv-sheet"' in page


def test_demo_preview_renders_before_and_after():
    import json
    _, raw = _demo_row()
    params = json.loads(raw.replace("&#34;", '"'))
    body = client.get("/demo/api/waiver/preview", params=params).text
    assert 'data-testid="add-drop-preview"' in body
    assert re.search(r'data-week-before="0\.\d+" data-week-after="0\.\d+"', body)
    assert body.count('class="pv-row') >= 10
    options = re.findall(r'<option value="([^"]+)"', body)
    assert len(options) > 5 and "· best" not in body
    # choosing another drop re-renders with that drop selected
    params["drop"] = options[-1]
    again = client.get("/demo/api/waiver/preview", params=params).text
    assert f'<option value="{options[-1]}" selected>' in again


def test_preview_says_so_when_it_cannot_project():
    body = client.get("/demo/api/waiver/preview", params={"player_key": "nobody", "name": "Ghost", "team": "TOR"}).text
    assert "Can't preview Ghost right now" in body


def test_live_preview_reuses_the_cached_week_and_last30_cache():
    from web.routes.projection import demo_matchup_inputs, week_projection
    inputs = demo_matchup_inputs()
    proj = week_projection(inputs)
    lm = pd.DataFrame([{"player_key": "465.p.1", "games_played": 10, "Goals": 3.0, "Hits": 20.0}])
    with (
        patch.object(waiver_routes, "get_league_key", return_value="465.l.999"),
        patch.object(waiver_routes, "my_team_key", return_value="465.l.999.t.1"),
        patch.object(waiver_routes, "make_session"),
        patch.object(waiver_routes, "_cached_week", return_value=(inputs, proj)) as cw,
        patch.object(waiver_routes.cache, "read_lastmonth_cache", return_value=lm),
        patch.object(waiver_routes, "fetch_lastmonth_batch") as fetch,
    ):
        app.dependency_overrides[waiver_routes.require_user] = lambda: type("U", (), {"session_id": "s", "access_token": {}})()
        try:
            body = client.get("/api/waiver/preview", params={"player_key": "465.p.1", "name": "Live Guy", "team": "TOR"}).text
        finally:
            app.dependency_overrides.pop(waiver_routes.require_user, None)
    cw.assert_called_once()
    fetch.assert_not_called()
    assert 'data-testid="add-drop-preview"' in body and "pv-row" in body
    assert 'href="https://hockey.fantasysports.yahoo.com/hockey/999"' in body


def test_swap_uses_the_player_simulation_when_given_opponent_draws():
    import numpy as np
    from analysis import win_sim
    opp = [{"player_key": "o", "player_name": "Opp", "team_abbr": "TOR", "status": ""}]
    opp_lm = {"o": {"games_played": 10, "Goals": 8.0, "Hits": 15.0}}
    theirs_sims = win_sim.simulate_team({"Goals": 7.0, "Hits": 26.0}, opp, opp_lm, {"TOR": 2}, ["Goals", "Hits"])
    res = swap_preview(my_roster=ROSTER, drop_key="b", theirs_sims=theirs_sims, **_kw())
    hits = next(r for r in res["rows"] if r["stat"] == "Hits")
    assert hits["chance_after"] > hits["chance_before"]
    assert res["week_after"] > res["week_before"]
    # same draws for the players who stay: dropping and re-adding the same player is no change
    same = swap_preview(my_roster=ROSTER, drop_key="b", theirs_sims=theirs_sims,
                        **_kw(add=ROSTER[1], add_lastmonth=LM["b"]))
    assert same["week_after"] == same["week_before"]


# ---------------------------------------------------------------------------
# Next week (h=nw): same sheet, judged against next week's opponent and schedule
# ---------------------------------------------------------------------------

def _demo_params():
    import json
    _, raw = _demo_row()
    return json.loads(raw.replace("&#34;", '"'))


def test_preview_offers_rest_of_week_and_next_week():
    body = client.get("/demo/api/waiver/preview", params=_demo_params()).text
    assert 'data-testid="preview-week-toggle"' in body
    assert re.search(r'name="h" value="tw" class="peer sr-only" checked', body)
    assert 'name="h" value="nw"' in body and "End-of-week totals" in body


def test_demo_next_week_preview_uses_next_weeks_schedule():
    from data import demo as demo_module
    params = _demo_params()
    this = client.get("/demo/api/waiver/preview", params=params).text
    nxt = client.get("/demo/api/waiver/preview", params={**params, "h": "nw"}).text
    assert re.search(r'name="h" value="nw" class="peer sr-only" checked', nxt)
    assert re.search(r'data-week-before="0\.\d+" data-week-after="0\.\d+"', nxt)
    assert "Next wk" in nxt and "Next week&#39;s totals" in nxt.replace("'", "&#39;")
    _, start, end = demo_module.load_next_week_slate()
    assert f"{start:%b} {start.day} – {end:%b} {end.day}" in nxt
    # a full week from nothing banked: different numbers from the rest of this week
    wk = lambda b: re.search(r'data-week-before="([^"]+)"', b).group(1)
    assert wk(this) != wk(nxt)
    # the drop choice survives the switch
    options = re.findall(r'<option value="([^"]+)"', nxt)
    again = client.get("/demo/api/waiver/preview", params={**params, "h": "nw", "drop": options[-1]}).text
    assert f'<option value="{options[-1]}" selected>' in again


def _live_preview(next_bundle):
    from web.routes import moves as moves_routes
    from web.routes.projection import demo_matchup_inputs, week_projection
    inputs = demo_matchup_inputs()
    proj = week_projection(inputs)
    lm = pd.DataFrame([{"player_key": "465.p.1", "games_played": 10, "Goals": 3.0, "Hits": 20.0}])
    with (
        patch.object(waiver_routes, "get_league_key", return_value="465.l.999"),
        patch.object(waiver_routes, "my_team_key", return_value="465.l.999.t.1"),
        patch.object(waiver_routes, "make_session"),
        patch.object(waiver_routes, "_cached_week", return_value=(inputs, proj)),
        patch.object(waiver_routes.cache, "read_lastmonth_cache", return_value=lm),
        patch.object(moves_routes, "_live_next", return_value=next_bundle(inputs)) as nx,
    ):
        app.dependency_overrides[waiver_routes.require_user] = lambda: type("U", (), {"session_id": "s", "access_token": {}})()
        try:
            body = client.get("/api/waiver/preview",
                              params={"player_key": "465.p.1", "name": "Live Guy", "team": "TOR", "h": "nw"}).text
        finally:
            app.dependency_overrides.pop(waiver_routes.require_user, None)
    nx.assert_called_once()
    return body


def test_live_next_week_preview_reuses_the_planners_next_week():
    from web.routes.moves import _demo_next
    body = _live_preview(_demo_next)
    assert 'data-testid="add-drop-preview"' in body and "Next wk" in body


def test_next_week_without_an_opponent_shows_totals_only():
    from web.routes.moves import _demo_next
    body = _live_preview(lambda inputs: {**_demo_next(inputs), "opp_roster": [], "opponent_name": ""})
    assert "set yet, so these are totals only" in body
    assert "pv-row" in body


def test_next_week_at_season_end_falls_back_to_this_week():
    body = _live_preview(lambda inputs: None)
    assert "no next week in this season." in body
    assert re.search(r'name="h" value="tw" class="peer sr-only" checked', body)
