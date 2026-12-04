"""
Rank available players by performance in selected stat categories.

All functions are pure pandas — no API calls, no Streamlit, no cache I/O.
They accept player DataFrames produced by data.players (season pools and
last-month batches) and return plain DataFrames ready for the UI to display.

Player DataFrame schema (from data.players):
    player_key        str
    player_name       str
    team_abbr         str
    display_position  str    e.g. "C,LW", "D", "G"
    status            str    injury flag, "" if healthy
    games_played      int    (lastmonth df only)
    <stat_name>       float  one column per enabled scoring category
"""

from __future__ import annotations

import pandas as pd

from analysis.projection import OUT_STATUSES, is_rate_stat
from analysis.team_scores import LOWER_IS_BETTER

# Metadata columns that are never stat categories.
_META_COLS: frozenset[str] = frozenset({
    "player_key", "player_name", "team_abbr",
    "display_position", "status", "games_played",
})


def rank_players(
    df: pd.DataFrame,
    selected_categories: list[str],
    lower_is_better: frozenset[str] | None = None,
) -> pd.DataFrame:
    """
    Add a composite_rank column and return df sorted ascending by it.

    For each selected category, players are ranked 1–N (1 = best). The
    composite_rank is the sum of those per-category ranks — lower is better.
    Ties within a category use method='min' (consistent with team_scores.py).

    If selected_categories is empty, returns df unchanged with
    composite_rank set to None for all rows.
    """
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER

    result = df.copy()

    if not selected_categories:
        result["composite_rank"] = None
        return result

    # Rank each category only among the players it applies to, scaled to the
    # whole list so a category with fewer eligible players (goalie stats) weighs
    # the same as one every skater has. Each player is then scored on the mean of
    # their applicable categories, times the number selected, so with no gaps the
    # composite is exactly the sum of ranks. Without this, ranking on Goals and
    # Wins together sank every skater (no Wins) and every goalie (no Goals).
    n = len(result)
    scaled = pd.DataFrame(index=result.index)
    for col in selected_categories:
        col_values = pd.to_numeric(result[col], errors="coerce")
        ascending = col in lower_is_better
        if ascending:
            # A coerced 0.0 (from '-', i.e. non-goalies in GAA) is "no value",
            # not the best possible value.
            col_values = col_values.replace(0.0, float("nan"))
        ranks = col_values.rank(method="min", ascending=ascending)
        valid = ranks.notna().sum()
        scaled[col] = ranks * (n / valid) if valid else ranks
    rank_sum = scaled.mean(axis=1, skipna=True) * len(selected_categories)

    result["composite_rank"] = rank_sum
    return result.sort_values("composite_rank", na_position="last").reset_index(drop=True)


# Percentile cut-offs for shade levels, best first: top 10% -> 4, top 25% -> 3,
# top 50% -> 2, top 75% -> 1, the rest -> 0. See docs/design-system.md "Rank shading".
_SHADE_CUTOFFS: tuple[tuple[float, int], ...] = ((0.10, 4), (0.25, 3), (0.50, 2), (0.75, 1))


def shade_levels(
    df: pd.DataFrame,
    categories: list[str],
    lower_is_better: frozenset[str] | None = None,
) -> pd.DataFrame:
    """
    Return a DataFrame (same index as df) with one int column per category
    giving the cell's shade level, 4 = best in the pool, 0 = weakest or missing.

    Levels come from each player's percentile rank within the whole df (not
    just the page being shown), so shading is stable across pages.
    Lower-is-better stats (GAA) rank ascending, and a coerced 0.0 counts as
    missing, matching rank_players().
    """
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER

    out = pd.DataFrame(index=df.index)
    for col in categories:
        if col not in df.columns:
            continue
        values = pd.to_numeric(df[col], errors="coerce")
        ascending = col in lower_is_better
        if ascending:
            values = values.replace(0.0, float("nan"))
        n = values.notna().sum()
        if n == 0:
            out[col] = 0
            continue
        pct = values.rank(method="min", ascending=ascending) / n
        level = pd.Series(0, index=df.index)
        for cutoff, lvl in reversed(_SHADE_CUTOFFS):
            level = level.mask(pct <= cutoff, lvl)
        out[col] = level.where(values.notna(), 0).astype(int)
    return out


def filter_by_position(df: pd.DataFrame, position_group: str) -> pd.DataFrame:
    """
    Filter players by position group.

    position_group values:
        "All"       — no filter
        "Skaters"   — forwards and defensemen (excludes goalies)
        "Forwards"  — C, LW, RW
        "Defence"   — D only
        "Goalies"   — G only

    Filtering uses display_position (e.g. "C,LW", "D", "G"), splitting on
    commas and checking for overlap with the target position set.
    """
    if position_group == "All":
        return df

    targets: frozenset[str] = _POSITION_GROUPS.get(position_group, frozenset())
    if not targets:
        return df

    mask = df["display_position"].apply(
        lambda pos: bool(targets & set(pos.split(",")))
    )
    return df[mask].reset_index(drop=True)


_POSITION_GROUPS: dict[str, frozenset[str]] = {
    # Named groups
    "Skaters":  frozenset({"C", "LW", "RW", "F", "D"}),
    "Forwards": frozenset({"C", "LW", "RW", "F"}),
    "Defence":  frozenset({"D"}),
    "Goalies":  frozenset({"G"}),
    # Individual position codes (used by the waiver wire pill buttons)
    "C":  frozenset({"C"}),
    "LW": frozenset({"LW"}),
    "RW": frozenset({"RW"}),
    "D":  frozenset({"D"}),
    "G":  frozenset({"G"}),
}


def project_rest_of_week(
    df: pd.DataFrame,
    categories: list[str],
    games_remaining: dict[str, int],
) -> pd.DataFrame:
    """
    Project each player's totals for the rest of the fantasy week.

    Same maths as analysis.projection.project_team_stats, per player:
        projected[stat] = last-30 total / games_played * games remaining this week
    Rate stats (GAA, SV%) are already per game, so they keep their last-30 value.

    Expects a last-30 frame (with games_played). Adds a games_remaining column.
    A team missing from games_remaining is unknown: its projections are NaN and
    the player ranks last. A player with 0 games played projects to 0, and so
    does a player ruled out by his status (OUT_STATUSES: IR, OUT, NA, SUSP),
    whose rate stats become NaN so he can't rank on a GAA he won't post.
    """
    out = df.copy()
    gr = out["team_abbr"].map(games_remaining).astype(float)
    gp = pd.to_numeric(out.get("games_played", pd.Series(0, index=out.index)), errors="coerce").fillna(0)
    ruled_out = out.get("status", pd.Series("", index=out.index)).fillna("").isin(OUT_STATUSES)
    per_game_scale = (gr / gp.where(gp > 0)).fillna(0).where(gr.notna())
    per_game_scale = per_game_scale.mask(ruled_out & gr.notna(), 0.0)
    for col in categories:
        if col not in out.columns:
            continue
        if is_rate_stat(col):
            out[col] = pd.to_numeric(out[col], errors="coerce").mask(ruled_out)
            continue
        # NaN means the stat doesn't apply (a goalie's Hits); keep it NaN so it shows a dash.
        out[col] = pd.to_numeric(out[col], errors="coerce") * per_game_scale
    out["games_remaining"] = gr
    return out
