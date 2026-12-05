"""
Move planner (Projection, Carlin 2026-12-05): bring a player back from an IR slot
and/or drop one, then compare projected totals and win chances before and after,
for the rest of this week or for next week.

Pure Python over the inputs the Projection page already has. No API calls. The
before/after maths is analysis.add_drop.compare_rosters, shared with the Waiver
Wire's add/drop preview.

A "week" here is a dict of compare_rosters' keyword arguments: current, theirs,
lastmonth_stats, games, stat_categories, swing, days, lower, team_games_lastmonth,
games_played_week, theirs_sims. Next week has current = {} (nothing banked yet).
"""

from __future__ import annotations

from analysis.add_drop import compare_rosters
from analysis.projection import OUT_STATUSES, is_goalie, is_rate_stat, start_share


def can_activate(player: dict) -> bool:
    """In an IR slot but not ruled out by his status: he can come back now."""
    return bool(player.get("on_ir")) and (player.get("status") or "") not in OUT_STATUSES


def roster_after(roster: list[dict], activate_key: str | None = None, drop_key: str | None = None) -> list[dict]:
    """The roster after the move: the dropped player gone, the activated one out of
    his IR slot (on_ir False), everyone else unchanged."""
    out = []
    for p in roster:
        if p["player_key"] == drop_key:
            continue
        out.append({**p, "on_ir": False} if p["player_key"] == activate_key else p)
    return out


def preview(roster: list[dict], week: dict, activate_key: str | None = None, drop_key: str | None = None) -> dict:
    """compare_rosters for one move in one week."""
    return compare_rosters(roster, roster_after(roster, activate_key, drop_key), **week)


def drop_options(roster: list[dict], week: dict, activate_key: str | None = None) -> list[dict]:
    """Everyone who could make room, with the week win chance after the move, best
    first. Players in IR slots aren't listed: dropping them doesn't free a spot.

    Returns [{"player_key", "week_after", "result"}]; without win chances (no
    opponent) the order is the roster's, and week_after is None.
    """
    out = []
    for p in roster:
        if p.get("on_ir") or p["player_key"] == activate_key:
            continue
        res = preview(roster, week, activate_key, p["player_key"])
        out.append({"player_key": p["player_key"], "week_after": res["week_after"], "result": res})
    out.sort(key=lambda r: -(r["week_after"] if r["week_after"] is not None else -1))
    return out


def player_line(
    player: dict,
    lastmonth_stats: dict[str, dict],
    games: dict[str, int],
    stats: list[str],
    team_games_lastmonth: dict[str, int] | None = None,
    n_games: int | None = None,
) -> dict[str, float | None]:
    """What one player is projected to add in the week: per-game pace x start share x
    games for counting stats, his rate for GAA/SV% (None if he doesn't play). Ignores
    his roster slot, so an IR player shows what he'd bring once activated. `n_games`
    overrides his team's games (the daily lineup fit's count, spec 051)."""
    lm = lastmonth_stats.get(player["player_key"], {})
    gp = lm.get("games_played", 0) or 0
    n = int(games.get(player.get("team_abbr", ""), 0) or 0) if n_games is None else n_games
    if gp <= 0 or (player.get("status") or "") in OUT_STATUSES:
        return {s: (None if is_rate_stat(s) else 0.0) for s in stats}
    share = start_share(player, gp, team_games_lastmonth)
    line = {}
    for s in stats:
        if is_rate_stat(s):
            line[s] = lm.get(s) if n and lm.get(s) else None
        else:
            line[s] = lm.get(s, 0.0) / gp * share * n
    return line


def shade_levels(values: list[float | None], lower: bool = False) -> list[int]:
    """Rank shading for one column across a few players: 4 = most (fewest when
    lower is better), down to 1; 0 for a zero or missing value. Equal values share
    a level; a column with one distinct value gets 3."""
    present = sorted({round(v, 3) for v in values if v}, reverse=not lower)
    out = []
    for v in values:
        if not v:
            out.append(0)
            continue
        if len(present) < 2:
            out.append(3)
            continue
        k = present.index(round(v, 3))
        out.append(4 - round(k * 3 / (len(present) - 1)))
    return out


def columns_for(player: dict, categories: list[dict]) -> list[dict]:
    """The enabled categories that count for this player's group (skater or goalie),
    as [{"name", "abbr"}]. Yahoo's position_types decide; the stat group is the
    fallback, as on the Projection roster grids."""
    pos_type = "G" if is_goalie(player) else "P"
    out = []
    for c in categories:
        if not c.get("is_enabled"):
            continue
        types = c.get("position_types")
        applies = pos_type in types if types else ((c.get("stat_group") == "goaltending") == (pos_type == "G"))
        if applies:
            out.append({"name": c["stat_name"], "abbr": c.get("abbreviation") or c["stat_name"]})
    return out
