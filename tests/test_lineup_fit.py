"""
Daily lineup fit (spec 051): on nights with more players than starting slots, the
weakest sit and score nothing. Pure functions, the settings parser, and the demo
Projection page and move planner. No network.
"""

from __future__ import annotations

import re

from unittest.mock import patch

from fastapi.testclient import TestClient

from analysis.lineup import eligible_slots, fit_days, fit_games, starting_slots
from analysis.projection import project_team_stats
from data import client as yahoo
from data import demo as demo_module
from web.main import app

client = TestClient(app)

CATS = [{"stat_id": 1, "stat_name": "Goals", "is_enabled": True}]


def _p(key, pos, team="TOR", **kw):
    return {"player_key": key, "player_name": key, "display_position": pos, "team_abbr": team, "status": "", **kw}


def test_starting_slots_leave_out_bench_and_ir():
    rp = [{"position": "C", "count": 2}, {"position": "Util", "count": 1}, {"position": "BN", "count": 4},
          {"position": "IR+", "count": 2}, {"position": "X", "count": 1, "is_starting_position": "0"}]
    assert starting_slots(rp) == {"C": 2, "Util": 1}


def test_eligible_slots():
    slots = {"C": 2, "LW": 2, "F": 1, "Util": 1, "G": 2}
    assert eligible_slots(_p("a", "C,LW"), slots) == ["C", "LW", "F", "Util"]
    assert eligible_slots(_p("d", "D"), slots) == ["Util"]
    assert eligible_slots(_p("g", "G"), slots) == ["G"]


def test_the_better_player_takes_the_last_slot():
    roster = [_p("star", "C"), _p("depth", "C")]
    lm = {"star": {"games_played": 10, "Goals": 8.0}, "depth": {"games_played": 10, "Goals": 1.0}}
    days = fit_days(roster, lm, {"d1": ["TOR"], "d2": ["TOR"]}, {"C": 1}, ["Goals"])
    assert days == {"star": ["d1", "d2"], "depth": []}


def test_a_dual_position_player_moves_over_to_make_room():
    # Star is C/LW; with one C and one LW slot both play: Star slides to LW.
    roster = [_p("star", "C,LW"), _p("c_only", "C")]
    lm = {"star": {"games_played": 10, "Goals": 8.0}, "c_only": {"games_played": 10, "Goals": 1.0}}
    days = fit_days(roster, lm, {"d1": ["TOR"]}, {"C": 1, "LW": 1}, ["Goals"])
    assert days == {"star": ["d1"], "c_only": ["d1"]}


def test_quiet_nights_have_room_for_everyone():
    roster = [_p("a", "C", "TOR"), _p("b", "C", "EDM")]
    lm = {k: {"games_played": 10, "Goals": 5.0} for k in ("a", "b")}
    days = fit_days(roster, lm, {"busy": ["TOR", "EDM"], "quiet": ["EDM"]}, {"C": 1}, ["Goals"])
    assert sorted(days["a"] + days["b"]) == ["busy", "quiet"]  # one of them sits the busy night


def test_projection_counts_only_lineup_games():
    roster = [_p("star", "C"), _p("depth", "C")]
    lm = {"star": {"games_played": 10, "Goals": 10.0}, "depth": {"games_played": 10, "Goals": 5.0}}
    lineup = {"nights": {"d1": ["TOR"], "d2": ["TOR"]}, "slots": {"C": 1}}
    every = project_team_stats({}, roster, lm, {"TOR": 2}, CATS)
    fitted = project_team_stats({}, roster, lm, {"TOR": 2}, CATS, lineup=lineup)
    assert every["Goals"] == 3.0  # 1/game x 2 + 0.5/game x 2
    assert fitted["Goals"] == 2.0  # depth sits both nights
    # Never more than his team's games, should the schedules disagree.
    assert fit_games(roster, lm, lineup, ["Goals"], games_remaining={"TOR": 1}) == {"star": 1, "depth": 0}
    assert fit_games(roster, lm, None, ["Goals"]) is None


def test_settings_carry_roster_positions():
    league = {
        "current_week": "5", "start_week": "1", "end_week": "25",
        "settings": {
            "stat_categories": {"stats": {"stat": []}},
            "roster_positions": {"roster_position": [
                {"position": "C", "position_type": "P", "count": "2", "is_starting_position": "1"},
                {"position": "BN", "count": "4", "is_starting_position": "0"},
            ]},
        },
    }
    with patch.object(yahoo, "_get", return_value={"fantasy_content": {"league": league}}):
        settings, _ = yahoo.get_settings_and_categories(None, "nhl.l.1")
    assert settings["roster_positions"] == [
        {"position": "C", "count": 2, "is_starting_position": "1"},
        {"position": "BN", "count": 4, "is_starting_position": "0"},
    ]
    assert starting_slots(settings["roster_positions"]) == {"C": 2}
    # A single position comes back from xmltodict as a dict, not a list.
    league["settings"]["roster_positions"] = {"roster_position": {"position": "G", "count": "2"}}
    assert yahoo._parse_roster_positions(league) == [{"position": "G", "count": 2, "is_starting_position": None}]


def test_demo_projection_marks_players_who_would_sit():
    body = client.get("/demo/projection/matchup", params={"team_key": demo_module.get_my_team_key()}).text
    # Week strip with the sit night hatched, and "2/3" = plays 2 of his team's 3 games.
    assert re.search(r'<i class="g s"[^>]*title="Lineup full: sits"', body)
    assert re.search(r'class="pj-fit" title="Plays \d of his team\'s \d games left: lineup full on the others">\d/\d<', body)
    assert "lineup full, he sits" in body  # the key, behind ⓘ


def test_demo_planner_hatches_nights_he_would_sit():
    pair = demo_module.get_projection_pair_data()
    key = next(p["player_key"] for p in pair["my_roster"] if p.get("on_ir") and not p.get("status"))
    body = client.get("/demo/api/projection/move", params={"activate": key}).text
    assert 'title="Lineup full: sits"' in body and "Hatched day = lineup full" in body
