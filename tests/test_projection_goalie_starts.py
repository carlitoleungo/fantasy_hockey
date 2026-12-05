"""Goalie start shares and the banked GAA/SV% blend in project_team_stats
(found by the win-chance backtest, docs/DECISIONS.md "Goalie starts")."""
from datetime import date
from unittest.mock import patch

import pytest

from analysis.projection import project_team_stats, start_share
from data import schedule

CATS = [{"stat_name": n, "is_enabled": True} for n in ("Wins", "Saves", "Goals Against Average", "Save Percentage")]
STARTER = {"player_key": "g1", "team_abbr": "EDM", "display_position": "G", "status": ""}
BACKUP = {"player_key": "g2", "team_abbr": "EDM", "display_position": "G", "status": ""}
SKATER = {"player_key": "s1", "team_abbr": "EDM", "display_position": "C,LW", "status": ""}
LM = {
    "g1": {"games_played": 10, "Wins": 6, "Saves": 250, "Goals Against Average": 2.0, "Save Percentage": 0.920},
    "g2": {"games_played": 4, "Wins": 2, "Saves": 100, "Goals Against Average": 3.0, "Save Percentage": 0.900},
}
REMAINING = {"EDM": 3}
TEAM_GAMES = {"EDM": 14}


def test_start_share_is_games_played_over_team_games():
    assert start_share(STARTER, 10, TEAM_GAMES) == pytest.approx(10 / 14)
    assert start_share(STARTER, 20, TEAM_GAMES) == 1.0  # capped
    assert start_share(SKATER, 10, TEAM_GAMES) == 1.0
    assert start_share(STARTER, 10, None) == 1.0  # unknown: old behaviour
    assert start_share(STARTER, 10, {"EDM": 0}) == 1.0


def test_goalie_tandem_projects_one_goalie_per_game():
    cur = {"Wins": 0.0, "Saves": 0.0, "Goals Against Average": float("nan"), "Save Percentage": float("nan")}
    out = project_team_stats(cur, [STARTER, BACKUP], LM, REMAINING, CATS, team_games_lastmonth=TEAM_GAMES)
    # 6 + 2 wins over the team's 14 games, times 3 games left
    assert out["Wins"] == pytest.approx(8 / 14 * 3)
    assert out["Saves"] == pytest.approx(350 / 14 * 3)
    old = project_team_stats(cur, [STARTER, BACKUP], LM, REMAINING, CATS)
    assert old["Wins"] == pytest.approx((0.6 + 0.5) * 3)  # both "start" every game


def test_rate_stats_blend_banked_rate_with_projected_starts():
    cur = {"Wins": 2.0, "Saves": 60.0, "Goals Against Average": 4.0, "Save Percentage": 0.880}
    out = project_team_stats(cur, [STARTER], LM, REMAINING, CATS,
                             team_games_lastmonth=TEAM_GAMES, games_played_week={"EDM": 2})
    share = 10 / 14
    banked_w, proj_w = share * 2, share * 3
    assert out["Goals Against Average"] == pytest.approx((4.0 * banked_w + 2.0 * proj_w) / (banked_w + proj_w))
    assert out["Save Percentage"] == pytest.approx((0.880 * banked_w + 0.920 * proj_w) / (banked_w + proj_w))


def test_rate_stats_without_banked_games_use_goalies_only():
    cur = {"Wins": 0.0, "Saves": 0.0, "Goals Against Average": float("nan"), "Save Percentage": float("nan")}
    out = project_team_stats(cur, [STARTER], LM, REMAINING, CATS,
                             team_games_lastmonth=TEAM_GAMES, games_played_week={"EDM": 2})
    assert out["Goals Against Average"] == pytest.approx(2.0)  # NaN banked: nothing to blend


def test_banked_rate_counts_even_with_no_games_left():
    cur = {"Wins": 2.0, "Saves": 60.0, "Goals Against Average": 4.0, "Save Percentage": 0.880}
    out = project_team_stats(cur, [STARTER], LM, {"EDM": 0}, CATS,
                             team_games_lastmonth=TEAM_GAMES, games_played_week={"EDM": 2})
    assert out["Goals Against Average"] == pytest.approx(4.0)


@pytest.mark.real_goalie_schedule
def test_goalie_schedule_context_counts_lastmonth_and_week_games():
    def slate(frm, to, include_finished=False):
        assert include_finished
        if frm == date(2026, 1, 5):  # this week so far: Mon, Tue
            return {"2026-01-05": ["EDM", "LAK"], "2026-01-06": ["EDM"]}
        return {"2025-12-10": ["EDM", "LAK"], "2025-12-12": ["EDM"]}

    with patch.object(schedule, "get_nightly_slate", side_effect=slate):
        lastmonth, played = schedule.get_goalie_schedule_context(["EDM", "LA"], date(2026, 1, 5), date(2026, 1, 7))
    assert lastmonth == {"EDM": 2, "LA": 1}
    assert played == {"EDM": 2, "LA": 1}


@pytest.mark.real_goalie_schedule
def test_goalie_schedule_context_falls_back_on_api_failure():
    import requests
    with patch.object(schedule, "get_nightly_slate", side_effect=requests.ConnectionError):
        assert schedule.get_goalie_schedule_context(["EDM"], date(2026, 1, 5), date(2026, 1, 7)) == ({}, {})


def test_fetch_games_covers_a_30_day_range():
    calls = []
    with patch.object(schedule, "_schedule_get", side_effect=lambda url: calls.append(url) or {"gameWeek": []}):
        schedule._fetch_games(date(2025, 12, 8), date(2026, 1, 6))
    assert len(calls) == 5  # one call per 7 days
