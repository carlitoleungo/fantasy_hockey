"""
Projected pace and running hot / cold marks (docs/specs/050-player-trending.md).

Projected pace is a skater's best-guess per-game rate for the next few weeks:

    base      = w * last30_pace + (1 - w) * season_pace
    prior     = (last_season_total + 20 * position_avg) / (last_season_gp + 20)
    projected = (base * season_gp + k * prior) / (season_gp + k)

`w` (how much the last 30 days count) and `k` (how many games of last season's level are
mixed in) are per category, fitted on NHL game logs 2023-24 and 2024-25 (backtest write-up:
https://claude.ai/artifact/1mmqWoKkXw7LQx3Xq9rNf6). Goalie stats keep their last-30 rates:
the recipe was tested on skaters only.

Marks compare projected pace with season pace:
    running hot  (down) when projected <= season * (1 - MARK_BAR), any trendable category
    running cold (up)   when projected >= season * (1 + MARK_BAR), Shots and Hits only
for players in the top half of the pool for that category.

Pure Python: no framework, no API calls, no cache I/O.
"""
from __future__ import annotations

# (w, k) by Yahoo stat abbreviation. Other skater counting stats use DEFAULT_WK.
RECIPE: dict[str, tuple[float, float]] = {
    "G": (0.0, 60),
    "A": (0.10, 40),
    "P": (0.15, 30),
    "PPP": (0.25, 40),
    "SOG": (0.20, 15),
    "FW": (0.40, 5),
    "HIT": (0.25, 10),
    "BLK": (0.15, 30),
    "PIM": (0.05, 80),
}
DEFAULT_WK: tuple[float, float] = (0.10, 40)

# Games of position average mixed into last season's rate, so a short season isn't gospel.
PRIOR_GAMES = 20

# Goalie categories: projected from last-30 rates as before (not covered by the backtest).
GOALIE_ABBRS: frozenset[str] = frozenset(
    {"W", "L", "GA", "GAA", "SA", "SV", "SV%", "SHO", "GS", "GP", "OTL", "TOI", "QS", "GSAA"}
)

# Categories that never get a mark: not count-like, or untested.
NO_MARK: frozenset[str] = frozenset({"+/-"})
# Running cold (up) is only shown where the backtest found it beat unmarked players.
COLD_OK: frozenset[str] = frozenset({"SOG", "HIT"})
MARK_BAR = 0.15
# A player gets the name-line mark when at least this many in-view categories run hot.
PLAYER_MIN_HOT = 2


def recipe_for(abbr: str) -> tuple[float, float] | None:
    """(w, k) for a category, or None for goalie categories (keep last-30 rates)."""
    if abbr in GOALIE_ABBRS:
        return None
    return RECIPE.get(abbr, DEFAULT_WK)


def prior_rate(prev_total: float | None, prev_gp: int | None, position_avg: float) -> float:
    """Last season's per-game rate, nudged toward the position average.

    No last season (rookie, back from abroad) gives the position average.
    """
    total = float(prev_total or 0.0)
    gp = int(prev_gp or 0)
    return (total + PRIOR_GAMES * position_avg) / (gp + PRIOR_GAMES)


def projected_pace(
    abbr: str,
    season_total: float,
    season_gp: int,
    last30_total: float | None,
    last30_gp: int | None,
    prior: float,
) -> float | None:
    """Projected per-game rate for one skater category.

    Without last-30 data the blend is just season pace. With no season games the projection
    is the prior. Returns None for goalie categories (caller keeps its last-30 rate).
    """
    wk = recipe_for(abbr)
    if wk is None:
        return None
    w, k = wk
    gp = int(season_gp or 0)
    if gp <= 0:
        return prior
    season_pace = float(season_total or 0.0) / gp
    if last30_gp:
        base = w * (float(last30_total or 0.0) / last30_gp) + (1 - w) * season_pace
    else:
        base = season_pace
    return (base * gp + k * prior) / (gp + k)


def position_group(display_position: str) -> str:
    """'D' for defencemen, 'F' for every other skater."""
    positions = (display_position or "").split(",")
    return "D" if positions == ["D"] else "F"


def position_averages(players: list[dict], abbrs: list[str], name_of: dict[str, str]) -> dict:
    """Per-game league averages by position group from season rows.

    players: [{display_position, games_played, <stat_name>: total, ...}] (season totals).
    Returns {"F": {abbr: rate}, "D": {abbr: rate}}; a group with no games falls back to the
    other group, then 0.
    """
    sums: dict[str, dict[str, float]] = {"F": {}, "D": {}}
    games = {"F": 0, "D": 0}
    for p in players:
        if "G" in (p.get("display_position") or "").split(","):
            continue
        gp = int(p.get("games_played") or 0)
        if gp <= 0:
            continue
        grp = position_group(p.get("display_position", ""))
        games[grp] += gp
        for abbr in abbrs:
            sums[grp][abbr] = sums[grp].get(abbr, 0.0) + float(p.get(name_of[abbr], 0.0) or 0.0)
    out: dict[str, dict[str, float]] = {}
    for grp in ("F", "D"):
        other = "D" if grp == "F" else "F"
        g = games[grp] or games[other]
        src = sums[grp] if games[grp] else sums[other]
        out[grp] = {a: (src.get(a, 0.0) / g if g else 0.0) for a in abbrs}
    return out


def blend_player(
    player: dict,
    season: dict | None,
    lastmonth: dict | None,
    prev: dict | None,
    pos_avg: dict[str, dict[str, float]],
    categories: list[dict],
) -> dict[str, float]:
    """Projected pace per enabled skater category for one player: {stat_name: per-game}.

    season / lastmonth / prev: {stat_name: total, ..., games_played: int} (any may be None).
    Goalie categories, and players with no season or last-30 games, are left out.
    """
    grp = position_group(player.get("display_position", ""))
    s, l30, pv = season or {}, lastmonth or {}, prev or {}
    sgp = int(s.get("games_played") or 0)
    lgp = int(l30.get("games_played") or 0)
    if sgp <= 0 and lgp <= 0:
        return {}
    out: dict[str, float] = {}
    for cat in categories:
        if not cat.get("is_enabled"):
            continue
        name, abbr = cat["stat_name"], cat.get("abbreviation", "")
        if recipe_for(abbr) is None:
            continue
        prior = prior_rate(pv.get(name), pv.get("games_played"), pos_avg.get(grp, {}).get(abbr, 0.0))
        if sgp > 0:
            pace = projected_pace(abbr, s.get(name, 0.0), sgp, l30.get(name), lgp, prior)
        else:  # no season row (shouldn't happen live): treat last 30 as the season so far
            pace = projected_pace(abbr, l30.get(name, 0.0), lgp, None, None, prior)
        out[name] = pace
    return out


def paced_lastmonth(
    lastmonth_stats: dict[str, dict],
    paces: dict[str, dict[str, float]],
) -> dict[str, dict]:
    """Rewrite last-30 rows so per_game = total / games_played gives the projected pace.

    Keeps games_played (goalie start share depends on it) and every stat without a pace
    (goalie stats). Lets analysis.projection.project_team_stats use projected pace unchanged.
    """
    out: dict[str, dict] = {}
    for key, row in lastmonth_stats.items():
        new = dict(row)
        gp = int(row.get("games_played") or 0)
        pace = paces.get(key) or {}
        if gp > 0:
            for name, rate in pace.items():
                new[name] = rate * gp
        out[key] = new
    return out


def category_marks(
    abbr: str,
    projected: float | None,
    season_pace: float,
    top_half: bool,
) -> str | None:
    """'hot' (running hot, expect fewer), 'cold' (expect more, Shots/Hits only) or None."""
    if projected is None or abbr in NO_MARK or not top_half or season_pace <= 0:
        return None
    diff = (projected - season_pace) / season_pace
    if diff <= -MARK_BAR:
        return "hot"
    if diff >= MARK_BAR and abbr in COLD_OK:
        return "cold"
    return None


def player_mark(cat_marks: dict[str, str | None], in_view: list[str]) -> str | None:
    """Name-line mark: 'hot' when PLAYER_MIN_HOT+ in-view categories run hot and none run cold."""
    marks = [cat_marks.get(c) for c in in_view]
    if marks.count("hot") >= PLAYER_MIN_HOT and "cold" not in marks:
        return "hot"
    return None


def top_half_thresholds(rows: list[dict[str, float]], names: list[str]) -> dict[str, float]:
    """Median season pace per category across a pool: rows are {stat_name: season pace}.

    A player is 'top half' in a category when his pace is >= the median (and above 0).
    """
    out: dict[str, float] = {}
    for name in names:
        vals = sorted(r[name] for r in rows if name in r)
        out[name] = vals[len(vals) // 2] if vals else float("inf")
    return out


def mark_rows(
    rows: list[dict],
    categories: list[dict],
    in_view: list[str],
) -> dict[str, dict]:
    """Marks for a pool of players.

    rows: [{"key", "season_pace": {stat_name: pace}, "projected": {stat_name: pace}}].
    in_view: stat names shown (ranked categories on Waiver, all on Projection).
    Returns {key: {"cats": {stat_name: 'hot'|'cold'}, "player": 'hot'|None,
                   "hot": [abbr...], "cold": [abbr...]}} for players with any mark.
    """
    abbr_of = {c["stat_name"]: c.get("abbreviation", "") for c in categories}
    names = [n for n in in_view if recipe_for(abbr_of.get(n, "")) is not None]
    median = top_half_thresholds([r["season_pace"] for r in rows], names)
    out: dict[str, dict] = {}
    for r in rows:
        cats: dict[str, str] = {}
        for n in names:
            sp = r["season_pace"].get(n)
            if sp is None:
                continue
            m = category_marks(abbr_of[n], r["projected"].get(n), sp, sp > 0 and sp >= median[n])
            if m:
                cats[n] = m
        if not cats:
            continue
        out[r["key"]] = {
            "cats": cats,
            "player": player_mark(cats, names),
            "hot": [abbr_of[n] for n in names if cats.get(n) == "hot"],
            "cold": [abbr_of[n] for n in names if cats.get(n) == "cold"],
        }
    return out


def projected_rates(
    roster: list[dict],
    season_stats: dict[str, dict],
    lastmonth_stats: dict[str, dict],
    prev_stats: dict[str, dict],
    pos_avg: dict[str, dict[str, float]],
    categories: list[dict],
) -> dict[str, dict[str, float]]:
    """{player_key: {stat_name: projected rate per game played}} for every skater on a roster.

    Goalie categories are left out (callers keep last-30 rates for those). The stats dicts are
    {player_key: {stat_name: total, ..., games_played: int}}.
    """
    out: dict[str, dict[str, float]] = {}
    for p in roster:
        key = p["player_key"]
        pace = blend_player(
            p, season_stats.get(key), lastmonth_stats.get(key), prev_stats.get(key), pos_avg, categories
        )
        if pace:
            out[key] = pace
    return out
