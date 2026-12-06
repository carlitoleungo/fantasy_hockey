"""
Injured, inactive and suspended players on the Week Projection: they show their
Yahoo status tag and add nothing to projected totals. Day-to-day players still
count in full.
"""

from __future__ import annotations

import copy
import re

import pytest

from analysis import projection
from data import roster as roster_module
from tests.test_projection_breakdown_qa import client, _run  # noqa: F401  (fixture + helper)
from tests.test_roster import load

CATEGORIES = [{"stat_id": "1", "stat_name": "Goals", "is_enabled": True}]
LASTMONTH = {"p.1": {"games_played": 10, "Goals": 10.0}}
REMAINING = {"EDM": 2}


@pytest.mark.parametrize("status", sorted(projection.OUT_STATUSES))
def test_ruled_out_player_adds_nothing(status):
    roster = [{"player_key": "p.1", "team_abbr": "EDM", "status": status}]
    result = projection.project_team_stats({"Goals": 5.0}, roster, LASTMONTH, REMAINING, CATEGORIES)
    assert result["Goals"] == pytest.approx(5.0)


@pytest.mark.parametrize("status", ["", "DTD", "GTD"])
def test_healthy_and_day_to_day_players_count_in_full(status):
    roster = [{"player_key": "p.1", "team_abbr": "EDM", "status": status}]
    result = projection.project_team_stats({"Goals": 5.0}, roster, LASTMONTH, REMAINING, CATEGORIES)
    assert result["Goals"] == pytest.approx(7.0)


def test_player_without_status_key_counts():
    assert projection.is_out({"player_key": "p.1"}) is False


def test_roster_carries_yahoo_status():
    data = load("team_roster.json")
    data = copy.deepcopy(data)
    players = data["fantasy_content"]["team"]["roster"]["players"]["player"]
    active = [p for p in players if p.get("selected_position", {}).get("position") not in roster_module.IR_SLOTS]
    active[0]["status"] = "IR-LT"
    active[1].pop("status", None)

    from unittest.mock import patch
    with patch("data.roster._get", return_value=data):
        result = roster_module.get_team_roster(None, "t.1", date="2026-03-26")

    by_key = {p["player_key"]: p for p in result}
    assert by_key[active[0]["player_key"]]["status"] == "IR-LT"
    assert by_key[active[1]["player_key"]]["status"] == ""


def test_breakdown_shows_tag_and_dashes_for_ruled_out_player(client):  # noqa: F811
    my_roster = [
        {"player_key": "p.one", "player_name": "Hurt Player", "team_abbr": "EDM",
         "display_position": "C", "roster_slot": "C", "status": "IR-LT"},
        {"player_key": "p.wing", "player_name": "Fine Player", "team_abbr": "EDM",
         "display_position": "LW", "roster_slot": "LW", "status": "DTD"},
    ]
    body = _run(client, my_roster).text

    hurt_row = re.search(r"<tr[^>]*>\s*<td[^>]*title=\"Hurt Player\".*?</tr>", body, flags=re.S).group(0)
    assert 'class="pj-idle"' in hurt_row
    assert "IR-LT" in hurt_row
    assert "—" in hurt_row

    fine_row = re.search(r"<tr[^>]*>\s*<td[^>]*title=\"Fine Player\".*?</tr>", body, flags=re.S).group(0)
    assert "DTD" in fine_row
    assert "3.0" in fine_row  # 10 goals / 10 GP × 3 EDM games left
    assert "faded = ruled out, counts 0" in body


# ---------------------------------------------------------------------------
# Day-to-day toggle: count DTD/GTD players or leave them out, both teams at once
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["DTD", "GTD"])
def test_skip_day_to_day_leaves_them_out(status):
    roster = [{"player_key": "p.1", "team_abbr": "EDM", "status": status}]
    counted = projection.project_team_stats({"Goals": 5.0}, roster, LASTMONTH, REMAINING, CATEGORIES)
    skipped = projection.project_team_stats(
        {"Goals": 5.0}, roster, LASTMONTH, REMAINING, CATEGORIES, skip_day_to_day=True
    )
    assert counted["Goals"] == pytest.approx(7.0)
    assert skipped["Goals"] == pytest.approx(5.0)


def _verdicts(body: str) -> dict[str, list[str]]:
    """{"count"|"skip": [my wins, ties, their wins]} from each rendered scoreboard."""
    out = {}
    for key in ("count", "skip"):
        m = re.search(rf'data-outcome="{key}"', body)
        if not m:
            continue
        section = body[m.start():body.index(f'data-categories="{key}"')]
        me = re.search(r'data-side="me">(\d+)<', section).group(1)
        opp = re.search(r'data-side="opp">(\d+)<', section).group(1)
        ties = re.search(r'>(\d+) tied<', section)
        out[key] = [me, ties.group(1) if ties else "0", opp]
    return out


def test_toggle_renders_both_outcomes_when_someone_is_day_to_day(client):  # noqa: F811
    # p.one (DTD, 3 EDM games, 1 goal/game) flips Goals: 5 + 3 = 8 vs opp 5 + 1 = 6.
    my_roster = [
        {"player_key": "p.one", "player_name": "Maybe Player", "team_abbr": "EDM",
         "display_position": "C", "roster_slot": "C", "status": "DTD"},
    ]
    body = _run(client, my_roster).text

    assert "Day-to-day (1)" in body and "Applies to both teams" in body
    verdicts = _verdicts(body)
    assert verdicts["count"][0] == "1"   # Goals won when he counts
    assert verdicts["skip"][2] == "1"    # lost when he's left out
    assert "pj-dtd" in body


def test_no_toggle_without_day_to_day_players(client):  # noqa: F811
    my_roster = [
        {"player_key": "p.one", "player_name": "Fine Player", "team_abbr": "EDM",
         "display_position": "C", "roster_slot": "C", "status": ""},
    ]
    body = _run(client, my_roster).text

    assert "Day-to-day (" not in body
    assert 'data-categories="skip"' not in body
    assert 'id="pj-categories"' in body


# ---------------------------------------------------------------------------
# IR-slot players: shown on the page, counting nothing
# ---------------------------------------------------------------------------

def test_ir_slot_player_adds_nothing_even_when_healthy():
    roster = [{"player_key": "p.1", "team_abbr": "EDM", "status": "", "on_ir": True}]
    result = projection.project_team_stats({"Goals": 5.0}, roster, LASTMONTH, REMAINING, CATEGORIES)
    assert result["Goals"] == pytest.approx(5.0)


def test_ir_slot_player_is_listed_tagged_and_dimmed(client):  # noqa: F811
    my_roster = [
        {"player_key": "p.one", "player_name": "Stashed Player", "team_abbr": "EDM",
         "display_position": "C", "roster_slot": "IR+", "status": "", "on_ir": True},
        {"player_key": "p.wing", "player_name": "Fine Player", "team_abbr": "EDM",
         "display_position": "LW", "roster_slot": "LW", "status": ""},
    ]
    body = _run(client, my_roster).text

    row = re.search(r"<tr[^>]*>\s*<td[^>]*title=\"Stashed Player\".*?</tr>", body, flags=re.S).group(0)
    assert "pj-idle" in row and "—" in row
    # The IR+ slot shows as a slot label, not an injury tag; healthy, so "activate".
    assert 'data-slot="IR+"' in row and "slot-act" in row and "tag-out" not in row


def test_out_player_in_ir_slot_shows_slot_and_one_status_tag(client):  # noqa: F811
    """Svechnikov case: in an IR slot and ruled out. One status tag (OUT), the slot apart."""
    my_roster = [
        {"player_key": "p.one", "player_name": "Hurt Player", "team_abbr": "CAR",
         "display_position": "RW", "roster_slot": "IR", "status": "O", "on_ir": True},
        {"player_key": "p.wing", "player_name": "Fine Player", "team_abbr": "EDM",
         "display_position": "LW", "roster_slot": "BN", "status": ""},
    ]
    body = _run(client, my_roster).text

    row = re.search(r"<tr[^>]*>\s*<td[^>]*title=\"Hurt Player\".*?</tr>", body, flags=re.S).group(0)
    assert row.count('class="tag ') == 1 and ">OUT<" in row
    assert 'data-slot="IR"' in row and "slot-off" in row and "slot-act" not in row
    bench = re.search(r"<tr[^>]*>\s*<td[^>]*title=\"Fine Player\".*?</tr>", body, flags=re.S).group(0)
    assert 'data-slot="BN"' in bench and 'class="tag ' not in bench
