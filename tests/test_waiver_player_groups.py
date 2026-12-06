"""Waiver Wire ranks skaters or goalies, never both; hides players who aren't active;
never suggests chasing Shutouts (Carlin, 2026-12-06). Demo snapshot only; no network."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from analysis import player_groups
from data import demo
from web.main import app

client = TestClient(app)

_CATS = [
    {"stat_name": "Goals", "is_enabled": True, "position_types": ["P"], "stat_group": "offense"},
    {"stat_name": "Assists", "is_enabled": True, "position_types": ["P", "G"], "stat_group": "offense"},
    {"stat_name": "Wins", "is_enabled": True, "position_types": ["G"], "stat_group": "goaltending"},
    {"stat_name": "Saves", "is_enabled": True, "stat_group": "goaltending"},
    {"stat_name": "Goals Against", "is_enabled": False, "position_types": ["G"]},
]


# --- analysis.player_groups ------------------------------------------------

def test_category_groups_use_position_types_with_skaters_winning_shared_ones():
    assert player_groups.category_groups(_CATS) == {
        "Goals": "P", "Assists": "P", "Wins": "G", "Saves": "G",
    }


def test_in_group_splits_on_composite_positions():
    df = pd.DataFrame({"display_position": ["C,LW", "D", "G", "LW"], "player_key": list("abcd")})
    assert list(player_groups.in_group(df, "P")["player_key"]) == ["a", "b", "d"]
    assert list(player_groups.in_group(df, "G")["player_key"]) == ["c"]


def test_active_only_drops_not_active_and_non_roster_but_keeps_injured():
    df = pd.DataFrame({"status": ["", "NA", "IR-NR", "IR", "IR-LT", "DTD", None], "player_key": list("abcdefg")})
    assert list(player_groups.active_only(df)["player_key"]) == ["a", "d", "e", "f", "g"]


def test_suggestable_drops_shutouts():
    assert player_groups.suggestable(["Hits", "Shutouts", "Wins"]) == ["Hits", "Wins"]


def test_default_group_follows_the_first_group_present():
    groups = player_groups.category_groups(_CATS)
    assert player_groups.default_group(["Wins", "Goals"], groups) == "P"
    assert player_groups.default_group(["Wins"], groups) == "G"
    assert player_groups.default_group([], groups) == "P"


# --- page ------------------------------------------------------------------

def test_page_has_a_skaters_goalies_switch_and_chips_follow_it():
    body = client.get("/demo/waiver").text
    assert 'data-testid="waiver-group"' in body
    assert 'name="group" value="P" class="sr-only peer" x-model="group" checked' in body
    # Goalie categories are tagged and hidden while skaters are shown.
    assert 'value="Wins" data-group="G"' in body
    assert "<label x-show=\"group === 'G'\" style=\"display: none\">" in body
    assert 'value="Hits" data-group="P"' in body


def test_page_opens_on_goalies_when_only_goalie_categories_are_asked_for():
    body = client.get("/demo/waiver?stats=Wins&stats=Saves").text
    assert 'name="group" value="G" class="sr-only peer" x-model="group" checked' in body
    assert "Goalies · Season" in body
    # Rising is skater-only: hidden on goalies.
    assert "x-show=\"group === 'P'\" style=\"display: none\" title=\"Only players producing" in body


def test_group_in_the_link_wins():
    body = client.get("/demo/waiver?stats=Hits&group=G").text
    assert 'name="group" value="G" class="sr-only peer" x-model="group" checked' in body


def test_suggested_categories_never_include_shutouts():
    weak = ["Powerplay Points", "Shutouts", "Wins"]
    with patch("web.routes.waiver.weak_categories", return_value=weak):
        body = client.get("/demo/waiver").text
    assert 'value="Shutouts" data-group="G" class="sr-only peer">' in body
    assert 'value="Wins" data-group="G" class="sr-only peer" checked' in body
    assert 'value="Powerplay Points" data-group="P" class="sr-only peer" checked' in body


# --- ranking ---------------------------------------------------------------

def _post(**data):
    resp = client.post("/demo/api/waiver/players", data={"period": "Season", **data})
    assert resp.status_code == 200
    return resp.text


def _names(group: str) -> set[str]:
    pool = player_groups.in_group(demo.load_season_pool(), group)
    return set(pool["player_name"])


def test_skaters_ranking_drops_goalie_categories_and_goalies():
    body = _post(stats=["Goals", "Wins"])
    assert not any(n in body for n in _names("G"))
    assert 'title="Wins"' not in body
    assert 'title="Goals"' in body


def test_goalies_ranking_drops_skater_categories_and_skaters():
    body = _post(stats=["Goals", "Wins"], group="G", positions=["C"])
    assert any(n in body for n in _names("G"))
    assert not any(n in body for n in _names("P"))
    assert 'title="Goals"' not in body


def test_only_other_group_categories_gives_the_pick_categories_state():
    body = _post(stats=["Wins"])
    assert "Select one or more stat categories" in body


def test_not_active_players_are_hidden():
    pool = demo.load_season_pool()
    hidden = pool[pool["status"].isin(player_groups.NOT_ACTIVE_STATUSES)]
    assert not hidden.empty  # the demo has NA and IR-NR players
    skater_stats = ["Goals", "Assists", "Points", "Hits", "Blocks", "Shots on Goal"]
    bodies = _post(stats=skater_stats) + _post(stats=["Wins", "Saves"], group="G")
    for name in hidden["player_name"]:
        assert name not in bodies
    assert ">NA</span>" not in bodies


def test_row_count_is_active_skaters_only():
    pool = demo.load_season_pool()
    expected = len(player_groups.active_only(player_groups.in_group(pool, "P")))
    assert expected < len(player_groups.in_group(pool, "P"))
    assert f'card-bar-no">No. {expected}' in _post(stats=["Goals"])


def test_projection_find_pickups_skips_luck_categories_but_still_highlights_them():
    """Projection's Find pickups is a Waiver suggestion too: a luck category (Shutouts)
    stays highlighted as a weak spot but isn't in the link."""
    import re

    from data.demo import get_my_team_key

    url = f"/demo/projection/matchup?team_key={get_my_team_key()}"
    targets = re.findall(r'<tr data-category="([^"]+)" data-target', client.get(url).text)
    assert targets
    luck = targets[0]
    with patch("analysis.player_groups.RANDOM_CATEGORIES", frozenset({luck})):
        body = client.get(url).text
    assert f'<tr data-category="{luck}" data-target' in body
    link = re.search(r'href="(/demo/waiver\?period=Rest\+of\+week[^"]*)"', body).group(1)
    assert "stats=" + luck.replace(" ", "%20") not in link.replace("&amp;", "&")
