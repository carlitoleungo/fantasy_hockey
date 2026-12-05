"""Player-level simulation of the rest of the week (analysis/win_sim.py)."""
import numpy as np
import pytest

from analysis import win_sim

STATS = ["Goals", "Assists", "Points", "Powerplay Points", "Shots on Goal", "Hits",
         "Plus/Minus", "Penalty Minutes", "Wins", "Goals Against Average", "Saves", "Shutouts"]
LOWER = frozenset({"Goals Against Average"})


def skater(key, team="EDM", pos="C"):
    return {"player_key": key, "team_abbr": team, "display_position": pos, "status": ""}


LM = {
    "s1": {"games_played": 10, "Goals": 5, "Assists": 10, "Points": 15, "Powerplay Points": 5,
           "Shots on Goal": 30, "Hits": 20, "Plus/Minus": 3, "Penalty Minutes": 6},
    "g1": {"games_played": 10, "Wins": 6, "Goals Against Average": 2.5, "Saves": 260, "Shutouts": 1},
}
ZERO = {s: 0.0 for s in STATS}


def sim(roster, games, current=None, **kw):
    return win_sim.simulate_team(current or ZERO, roster, LM, games, STATS, **kw)


def test_means_match_pace_times_games():
    out = sim([skater("s1")], {"EDM": 4}, n_sims=4000)
    m = dict(zip(STATS, out.mean(0)))
    assert m["Goals"] == pytest.approx(2.0, rel=0.08)
    assert m["Points"] == pytest.approx(6.0, rel=0.06)
    assert m["Shots on Goal"] == pytest.approx(12.0, rel=0.05)
    assert m["Hits"] == pytest.approx(8.0, rel=0.06)


def test_points_are_goals_plus_assists_and_ppp_within_points():
    out = sim([skater("s1")], {"EDM": 4})
    g, a, p, ppp, sog = (out[:, STATS.index(s)] for s in ("Goals", "Assists", "Points", "Powerplay Points", "Shots on Goal"))
    assert np.array_equal(p, g + a)
    assert (ppp <= p).all() and (sog >= g).all()


def test_banked_stats_are_added_and_no_games_means_banked_only():
    cur = {**ZERO, "Goals": 7.0}
    out = sim([skater("s1")], {"EDM": 0}, current=cur)
    assert (out[:, STATS.index("Goals")] == 7.0).all()


def test_goalie_start_share_scales_wins():
    full = sim([skater("g1", pos="G")], {"EDM": 4}, n_sims=4000)
    half = sim([skater("g1", pos="G")], {"EDM": 4}, n_sims=4000, team_games_lastmonth={"EDM": 20})
    w = STATS.index("Wins")
    assert half[:, w].mean() == pytest.approx(full[:, w].mean() / 2, rel=0.1)


def test_gaa_blends_banked_rate():
    cur = {**ZERO, "Goals Against Average": 5.0}
    out = sim([skater("g1", pos="G")], {"EDM": 1}, current=cur, n_sims=4000,
              team_games_lastmonth={"EDM": 10}, games_played_week={"EDM": 3})
    gaa = out[:, STATS.index("Goals Against Average")]
    assert 2.5 < np.nanmean(gaa) < 5.0  # 3 banked starts at 5.0, about 1 more at 2.5


def test_gaa_is_nan_when_no_goalie_plays():
    out = sim([skater("s1")], {"EDM": 3}, current={**ZERO, "Goals Against Average": float("nan")})
    assert np.isnan(out[:, STATS.index("Goals Against Average")]).all()


def test_same_inputs_same_numbers_and_swaps_only_move_swapped_players():
    a = sim([skater("s1"), skater("g1", pos="G")], {"EDM": 3})
    b = sim([skater("s1"), skater("g1", pos="G")], {"EDM": 3})
    assert np.array_equal(a, b)
    # dropping the goalie leaves the skater's draws untouched
    c = sim([skater("s1")], {"EDM": 3})
    assert np.array_equal(a[:, STATS.index("Goals")], c[:, STATS.index("Goals")])


def test_even_matchup_is_a_coin_flip_and_mirror_sums_to_one():
    a = sim([skater("s1"), skater("g1", pos="G")], {"EDM": 3}, seed=1)
    b = sim([skater("s1"), skater("g1", pos="G")], {"EDM": 3}, seed=2)
    per_ab, wk_ab = win_sim.chances(a, b, STATS, LOWER, 3)
    per_ba, wk_ba = win_sim.chances(b, a, STATS, LOWER, 3)
    assert wk_ab + wk_ba == pytest.approx(1.0)
    assert 0.35 < wk_ab < 0.65
    for s in STATS:
        assert per_ab[s] + per_ba[s] == pytest.approx(1.0)


def test_widen_pulls_toward_half_early_and_not_on_last_day():
    assert win_sim.widen(0.9, 7) < 0.9
    assert win_sim.widen(0.9, 7) > 0.5
    assert win_sim.widen(0.9, 1) == pytest.approx(0.9)
    assert win_sim.widen(1.0, 0) == 1.0  # week over: the result stands
    assert win_sim.widen(1.0, 7) < 1.0   # a 500-0 sweep on Monday is not certain
    assert win_sim.temperature(7) == pytest.approx(1 + win_sim.WIDEN_K_CATEGORY)
    assert win_sim.temperature(1, week=True) == 1.0


def test_lower_is_better_and_nan_handling():
    mine = np.array([[2.0], [3.0], [np.nan]])
    theirs = np.array([[3.0], [3.0], [2.0]])
    r = win_sim.outcomes(mine, theirs, [True])
    assert r[:, 0].tolist() == [1.0, 0.5, 0.0]


def test_unsupported_rate_stat_gets_no_chance():
    stats = ["Goals", "Faceoff Win Percentage"]
    a = win_sim.simulate_team({"Goals": 1, "Faceoff Win Percentage": 0.5}, [], {}, {}, stats)
    per, _ = win_sim.chances(a, a, stats, frozenset(), 3)
    assert per["Faceoff Win Percentage"] is None and per["Goals"] == pytest.approx(0.5)


def test_ranges_are_ordered():
    out = sim([skater("s1")], {"EDM": 4})
    lo, hi = win_sim.ranges(out, STATS)["Shots on Goal"]
    assert lo < 12 < hi
