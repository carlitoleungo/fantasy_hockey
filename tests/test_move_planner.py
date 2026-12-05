"""
Move planner on Projection: Activate a healthy player in an IR slot (or tap anyone else
to drop him) and a sheet compares this week's or next week's totals and win chances
before and after. Pure functions plus the demo routes, and the live route with every
Yahoo call patched. No network.
"""

from __future__ import annotations

import re
from datetime import date
from unittest.mock import patch

from fastapi.testclient import TestClient

from analysis import moves
from data import demo as demo_module
from web.main import app
from web.routes import moves as move_routes
from web.routes.projection import demo_matchup_inputs, week_projection

client = TestClient(app)

CATS = [{"stat_id": 1, "stat_name": "Goals", "is_enabled": True, "position_types": ["P"]},
        {"stat_id": 2, "stat_name": "Hits", "is_enabled": True, "position_types": ["P"]},
        {"stat_id": 3, "stat_name": "Wins", "is_enabled": True, "position_types": ["G"]}]
ROSTER = [
    {"player_key": "a", "player_name": "Keeper", "team_abbr": "TOR", "display_position": "C", "status": ""},
    {"player_key": "b", "player_name": "Dud", "team_abbr": "TOR", "display_position": "LW", "status": ""},
    {"player_key": "n", "player_name": "Back", "team_abbr": "EDM", "display_position": "RW", "status": "",
     "roster_slot": "IR+", "on_ir": True},
    {"player_key": "s", "player_name": "Hurt", "team_abbr": "EDM", "display_position": "D", "status": "O",
     "roster_slot": "IR", "on_ir": True},
]
LM = {"a": {"games_played": 10, "Goals": 10.0, "Hits": 10.0},
      "b": {"games_played": 10, "Goals": 0.0, "Hits": 0.0},
      "n": {"games_played": 10, "Goals": 5.0, "Hits": 30.0},
      "s": {"games_played": 10, "Goals": 9.0, "Hits": 9.0}}


def _week(**over):
    w = dict(
        current={"Goals": 4.0, "Hits": 20.0},
        theirs={"Goals": 7.0, "Hits": 26.0},
        lastmonth_stats=LM,
        games={"TOR": 2, "EDM": 3},
        stat_categories=CATS[:2],
        swing={"Goals": 3.0, "Hits": 8.0},
        days=4,
        lower=frozenset(),
    )
    w.update(over)
    return w


def test_only_healthy_ir_players_can_be_activated():
    assert moves.can_activate(ROSTER[2])
    assert not moves.can_activate(ROSTER[3])  # still out
    assert not moves.can_activate(ROSTER[0])  # not in an IR slot


def test_roster_after_activates_and_drops():
    after = moves.roster_after(ROSTER, activate_key="n", drop_key="b")
    keys = [p["player_key"] for p in after]
    assert "b" not in keys
    assert next(p for p in after if p["player_key"] == "n")["on_ir"] is False
    assert ROSTER[2]["on_ir"] is True  # the input is untouched


def test_activating_adds_his_games_and_dropping_takes_the_others_away():
    res = moves.preview(ROSTER, _week(), activate_key="n", drop_key="b")
    goals = next(r for r in res["rows"] if r["stat"] == "Goals")
    hits = next(r for r in res["rows"] if r["stat"] == "Hits")
    # before: 4 banked + Keeper 1/game x 2; after: + Back 0.5/game x 3, Dud gave nothing
    assert goals["before"] == 6.0 and goals["after"] == 7.5
    assert hits["before"] == 22.0 and hits["after"] == 31.0
    assert res["week_after"] > res["week_before"]


def test_drop_options_skip_ir_players_and_rank_by_week_chance():
    opts = moves.drop_options(ROSTER, _week(), activate_key="n")
    assert [o["player_key"] for o in opts] == ["b", "a"]  # dropping Dud costs nothing
    assert opts[0]["week_after"] >= opts[1]["week_after"]


def test_without_an_opponent_there_are_totals_but_no_chances():
    res = moves.preview(ROSTER, _week(theirs=None), drop_key="a")
    assert res["week_before"] is None and res["week_after"] is None
    goals = next(r for r in res["rows"] if r["stat"] == "Goals")
    assert goals["chance_after"] is None and goals["after"] == 4.0


def test_player_line_ignores_the_ir_slot_but_not_an_out_status():
    line = moves.player_line(ROSTER[2], LM, {"EDM": 3}, ["Goals", "Hits"])
    assert line == {"Goals": 1.5, "Hits": 9.0}
    assert moves.player_line(ROSTER[3], LM, {"EDM": 3}, ["Goals"]) == {"Goals": 0.0}


def test_shade_levels():
    assert moves.shade_levels([3.0, 1.0, 2.0, 0.0]) == [4, 1, 2, 0]
    assert moves.shade_levels([1.0, 3.0], lower=True) == [4, 1]
    assert moves.shade_levels([2.0, 2.0]) == [3, 3]


def test_columns_follow_the_players_group():
    assert [c["name"] for c in moves.columns_for(ROSTER[0], CATS)] == ["Goals", "Hits"]
    goalie = {"player_key": "g", "display_position": "G"}
    assert [c["name"] for c in moves.columns_for(goalie, CATS)] == ["Wins"]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

def _ir_key():
    pair = demo_module.get_projection_pair_data()
    return next(p["player_key"] for p in pair["my_roster"] if moves.can_activate(p))


def test_demo_has_a_healthy_player_in_an_ir_slot():
    # Demo parity: the planner's main path needs one.
    assert _ir_key()


def test_my_roster_offers_activate_and_tap_to_drop_but_not_the_opponents():
    me = demo_module.get_my_team_key()
    body = client.get("/demo/projection/matchup", params={"team_key": me}).text
    assert 'data-testid="activate"' in body and 'id="mv-body"' in body
    mine, opp = body.split('data-team="opp"')
    assert "Plan dropping" in mine and "Plan dropping" not in opp
    other = demo_module.get_projection_pair_data()["opp_team_key"]
    body = client.get("/demo/projection/matchup", params={"team_key": other}).text
    assert 'data-testid="activate"' not in body and 'id="mv-body"' not in body


def test_demo_activate_ranks_drops_without_a_best_tag():
    body = client.get("/demo/api/projection/move", params={"activate": _ir_key()}).text
    assert 'data-testid="move-planner"' in body and "Healthy · needs a roster spot" in body
    assert body.count("mv-pick") >= 5 and "mv-sel" in body
    assert "best" not in re.sub(r"<[^>]+>", " ", body).lower()
    pcts = [int(x) for x in re.findall(r'class="mv-pct">(\d+)%', body)]
    assert pcts == sorted(pcts, reverse=True)


def test_demo_next_week_has_its_own_dates_and_win_chance():
    body = client.get("/demo/api/projection/move", params={"activate": _ir_key(), "h": "nw"}).text
    nxt_start = demo_module.DEMO_WEEK[0].replace(day=demo_module.DEMO_WEEK[0].day + 7)
    assert f"{nxt_start:%b} {nxt_start.day}" in body
    assert "Next wk" in body and 'data-roll="mv-after"' in body


def test_demo_drop_only():
    pair = demo_module.get_projection_pair_data()
    key = next(p["player_key"] for p in pair["my_roster"] if not p.get("on_ir"))
    body = client.get("/demo/api/projection/move", params={"drop": key}).text
    assert "spot left empty" in body and "Find a replacement" in body and 'href="/demo/waiver"' in body


def test_planner_says_so_for_an_unknown_player():
    body = client.get("/demo/api/projection/move", params={"activate": "nobody"}).text
    assert "Can't plan this move right now" in body


def test_live_next_week_fetches_the_opponent_once_and_caches_it():
    inputs = demo_matchup_inputs()
    proj = week_projection(inputs)
    inputs = {**inputs, "opp_team_key": "465.l.999.t.5"}
    sb = {"week_start": "2026-01-12", "week_end": "2026-01-18",
          "matchups": [{"team_a_key": "465.l.999.t.1", "team_b_key": "465.l.999.t.7"}]}
    slate, _, _ = demo_module.load_next_week_slate()
    move_routes._next_cache.clear()
    with (
        patch.object(move_routes, "get_league_key", return_value="465.l.999"),
        patch.object(move_routes, "my_team_key", return_value="465.l.999.t.1"),
        patch.object(move_routes, "make_session"),
        patch.object(move_routes, "_cached_week", return_value=(inputs, proj)),
        patch.object(move_routes.scoreboard_module, "get_current_matchup", return_value=sb) as get_sb,
        patch.object(move_routes.schedule_module, "get_week_slates", return_value={"full": slate, "remaining": slate}),
        patch.object(move_routes.roster_module, "get_team_roster", return_value=inputs["opp_roster"]) as get_roster,
        patch.object(move_routes.players_module, "get_players_lastmonth_stats", return_value=inputs["lastmonth_stats"]),
        patch.object(move_routes.outlook_data, "live_season_stats", return_value={}),
        patch.object(move_routes.outlook_data, "live_prev_stats", return_value={}),
        patch.object(move_routes, "get_teams", return_value=[{"team_key": "465.l.999.t.7", "team_name": "Next Opp"}]),
    ):
        app.dependency_overrides[move_routes.require_user] = lambda: type("U", (), {"session_id": "s", "access_token": {}})()
        try:
            params = {"activate": _ir_key(), "h": "nw"}
            body = client.get("/api/projection/move", params=params).text
            client.get("/api/projection/move", params=params)
        finally:
            app.dependency_overrides.pop(move_routes.require_user, None)
    get_sb.assert_called_once_with(get_sb.call_args[0][0], "465.l.999", inputs["current_week"] + 1)
    get_roster.assert_called_once()
    assert "vs Next Opp" in body and "Jan 12 – Jan 18" in body
    assert 'href="https://hockey.fantasysports.yahoo.com/hockey/999"' in body


def test_live_next_week_at_season_end_falls_back_to_this_week():
    inputs = demo_matchup_inputs()
    proj = week_projection(inputs)
    move_routes._next_cache.clear()
    with (
        patch.object(move_routes, "get_league_key", return_value="465.l.999"),
        patch.object(move_routes, "my_team_key", return_value="465.l.999.t.1"),
        patch.object(move_routes, "make_session"),
        patch.object(move_routes, "_cached_week", return_value=(inputs, proj)),
        patch.object(move_routes.scoreboard_module, "get_current_matchup", side_effect=ValueError("no week")),
        patch.object(move_routes.schedule_module, "get_week_slates",
                     return_value={"full": demo_module.load_nightly_slate(), "remaining": {}}),
    ):
        app.dependency_overrides[move_routes.require_user] = lambda: type("U", (), {"session_id": "s", "access_token": {}})()
        try:
            body = client.get("/api/projection/move", params={"activate": _ir_key(), "h": "nw"}).text
        finally:
            app.dependency_overrides.pop(move_routes.require_user, None)
    assert "no next week in this season" in body
    assert date(2026, 1, 5).strftime("%b") in body
