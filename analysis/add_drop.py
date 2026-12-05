"""
Add/drop preview: how this week's projected totals and win chances change if a free
agent replaces someone on my roster.

Pure Python over the same inputs the Projection page uses (current totals, rosters,
last-30 stats, games remaining, the league's weekly swing). No API calls.

The dropped player's stats already banked this week stay (Yahoo keeps them); only his
remaining games go. The added player is projected like anyone else: last-30 pace times
his team's games left.
"""

from __future__ import annotations

import numpy as np

from analysis import win_sim
from analysis.projection import is_out, project_team_stats
from analysis.win_chance import category_chance, level, week_chance


def _chances(mine: dict, theirs: dict, stats: list[str], swing: dict, days: int, lower: frozenset) -> dict:
    return {s: category_chance(mine.get(s), theirs.get(s), swing.get(s), days, s in lower) for s in stats}


def swap_preview(
    *,
    my_current: dict[str, float],
    my_roster: list[dict],
    theirs: dict[str, float],
    lastmonth_stats: dict[str, dict],
    games_remaining: dict[str, int],
    stat_categories: list[dict],
    swing: dict[str, float],
    days: int,
    lower: frozenset[str],
    add: dict,
    add_lastmonth: dict,
    drop_key: str,
    team_games_lastmonth: dict[str, int] | None = None,
    games_played_week: dict[str, int] | None = None,
    theirs_sims: np.ndarray | None = None,
) -> dict:
    """Before/after for adding `add` (a roster-style dict: player_key, team_abbr, ...)
    and dropping `drop_key`.

    Returns {"week_before", "week_after", "rows": [{stat, before, after, delta,
    chance_before, chance_after, level_before, level_after, changed}]}. Chances are
    None where the swing is unknown.
    """
    stats = [c["stat_name"] for c in stat_categories if c["is_enabled"]]
    lm = {**lastmonth_stats, add["player_key"]: add_lastmonth}
    sched = {"team_games_lastmonth": team_games_lastmonth, "games_played_week": games_played_week}
    before = project_team_stats(my_current, my_roster, lm, games_remaining, stat_categories, **sched)
    roster_after = [p for p in my_roster if p["player_key"] != drop_key] + [add]
    after = project_team_stats(my_current, roster_after, lm, games_remaining, stat_categories, **sched)
    if theirs_sims is not None:
        # Player simulation (analysis/win_sim), the same draws before and after, so
        # the difference is the swap, not simulation noise.
        def sim(roster):
            mine = win_sim.simulate_team(my_current, roster, lm, games_remaining, stats,
                                         **sched)
            per, week = win_sim.chances(mine, theirs_sims, stats, lower, days)
            fallback = _chances(before if roster is my_roster else after, theirs, stats, swing, days, lower)
            return {s: (per[s] if per[s] is not None else fallback[s]) for s in stats}, week
        c0, w0 = sim(my_roster)
        c1, w1 = sim(roster_after)
    else:
        c0 = _chances(before, theirs, stats, swing, days, lower)
        c1 = _chances(after, theirs, stats, swing, days, lower)
        w0, w1 = week_chance(list(c0.values())), week_chance(list(c1.values()))
    rows = []
    for s in stats:
        l0, l1 = level(c0[s]), level(c1[s])
        rows.append({
            "stat": s,
            "before": before.get(s),
            "after": after.get(s),
            "delta": (after.get(s) or 0.0) - (before.get(s) or 0.0),
            "chance_before": c0[s],
            "chance_after": c1[s],
            "level_before": l0,
            "level_after": l1,
            "changed": bool(l0 and l1 and l0["key"] != l1["key"]),
        })
    return {
        "week_before": w0,
        "week_after": w1,
        "rows": rows,
    }


def drop_candidates(my_roster: list[dict], **kwargs) -> list[dict]:
    """Every droppable roster player with the week win chance after swapping him for
    the add, best result first. Takes swap_preview's keyword arguments, minus drop_key.
    Players already ruled out (IR, out) are listed too: dropping them costs nothing
    this week.
    """
    out = []
    for p in my_roster:
        res = swap_preview(my_roster=my_roster, drop_key=p["player_key"], **kwargs)
        out.append({
            "player_key": p["player_key"],
            "player_name": p.get("player_name", ""),
            "position": p.get("display_position", ""),
            "out": is_out(p),
            "week_after": res["week_after"],
        })
    out.sort(key=lambda r: (-(r["week_after"] if r["week_after"] is not None else -1), r["player_name"]))
    return out
