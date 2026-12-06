"""
Rising players: who is producing more lately, in a way the outlook believes.

"On the up" for a waiver pickup means two things at once:

1. **Producing more lately.** Across the categories being ranked, his last-30-day pace is at
   least RISE_BAR above his season pace.
2. **The outlook backs it.** His projected pace (spec 050: season, a little of the last 30
   days, and last season) is at or above his season pace. A surge that last season doesn't
   support is mostly luck (the spec 050 backtest), so it is left out.

The categories are added up as a composite: each category's per-game rate divided by the
pool's average season rate for it, so Hits don't drown out Goals. Skater count categories
only (the recipe's), +/- excluded; goalies never rise (the recipe is untested on them).

Backtest (NHL 2023-24 and 2024-25, waiver-level skaters, next 1 and 3 weeks): see
docs/DECISIONS.md, 2026-12-06 "Rising players".

Pure Python: no framework, no API calls, no cache I/O.
"""
from __future__ import annotations

from analysis.outlook import NO_MARK, blend_player, is_skater, recipe_for

RISE_BAR = 0.15
# Too few games and every pace is noise: a 10-game season or a 4-game month says little.
MIN_SEASON_GP = 10
MIN_LAST30_GP = 4


def _rate(row: dict, name: str, gp: int) -> float:
    return float(row.get(name) or 0.0) / gp


def rising_players(
    players: list[dict],
    season_stats: dict[str, dict] | None,
    lastmonth_stats: dict[str, dict] | None,
    prev_stats: dict[str, dict] | None,
    categories: list[dict],
    in_view: list[str],
) -> dict[str, dict]:
    """Players on the rise across the in-view categories.

    players: [{player_key, display_position, ...}]. The stats dicts are
    {player_key: {stat_name: total, ..., games_played: int}}.
    Returns {player_key: {"rise": last-30 over season, as a fraction (0.32 = +32 %)}},
    only for risers.
    """
    if not season_stats or not lastmonth_stats:
        return {}
    abbr_of = {c["stat_name"]: c.get("abbreviation", "") for c in categories if c.get("is_enabled")}
    names = [n for n in in_view
             if n in abbr_of and recipe_for(abbr_of[n]) is not None and abbr_of[n] not in NO_MARK]
    if not names:
        return {}
    prev_stats = prev_stats or {}

    rows = []
    for p in players:
        key = p["player_key"]
        s, l30 = season_stats.get(key) or {}, lastmonth_stats.get(key) or {}
        sgp, lgp = int(s.get("games_played") or 0), int(l30.get("games_played") or 0)
        if not is_skater(p) or sgp < MIN_SEASON_GP or lgp < MIN_LAST30_GP:
            continue
        rows.append((p, s, sgp, l30, lgp))
    if not rows:
        return {}

    # Pool average season pace per category: the composite's yardstick.
    scale = {}
    for n in names:
        avg = sum(_rate(s, n, sgp) for _, s, sgp, _, _ in rows) / len(rows)
        if avg > 0:
            scale[n] = avg
    if not scale:
        return {}

    out: dict[str, dict] = {}
    for p, s, sgp, l30, lgp in rows:
        season = sum(_rate(s, n, sgp) / scale[n] for n in scale)
        if season <= 0:
            continue
        last30 = sum(_rate(l30, n, lgp) / scale[n] for n in scale)
        pace = blend_player(p, s, l30, prev_stats.get(p["player_key"]), None, categories)
        projected = sum(pace.get(n, 0.0) / scale[n] for n in scale)
        rise = last30 / season - 1
        if rise >= RISE_BAR and projected >= season:
            out[p["player_key"]] = {"rise": rise}
    return out
