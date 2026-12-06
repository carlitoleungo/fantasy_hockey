"""
Season standing by category, all-play records and league percentiles.

Pure pandas over the matchups DataFrame (see analysis/team_scores.py for its schema).
No API calls: everything is derived from the weekly team totals already cached.

Definitions (docs/DECISIONS.md, "Season leaderboard"):
- Season value: a team's mean weekly total per category over completed weeks.
- Season rank: rank of those means per category (1 = best); Avg = mean of the ranks.
- Movement: the team's position with the latest completed week included, compared with
  its position without it. Positive = moved up.
- All-play: every week, every team plays every other team on all categories. More
  category wins = a W, fewer = an L, equal = a T. Removes schedule luck.
- Percentile: the share of the other teams a team beats on its season value (ties count
  half), 0-100.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from analysis.team_scores import LOWER_IS_BETTER, category_winner, stat_columns


def completed_weeks(df: pd.DataFrame) -> list[int]:
    """Weeks that count for the season: every week but the latest, which is in progress.

    The matchups cache always includes the current week (re-fetched as games are
    played), so its partial totals would drag down every mean. With a single week
    in the data, that week is all there is, so it is used.
    """
    weeks = sorted(int(w) for w in df["week"].unique())
    return weeks[:-1] if len(weeks) > 1 else weeks


def _season_means(df: pd.DataFrame, weeks: list[int]) -> pd.DataFrame:
    cols = stat_columns(df)
    part = df[df["week"].isin(weeks)]
    return part.groupby("team_name")[cols].mean()


def _rank_table(means: pd.DataFrame, lower_is_better: frozenset[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {col: means[col].rank(method="min", ascending=col in lower_is_better) for col in means.columns},
        index=means.index,
    )


def _positions(avg_rank: pd.Series) -> pd.Series:
    """League position from avg rank (1 = best); ties broken by team name for stability."""
    order = sorted(avg_rank.index, key=lambda t: (avg_rank[t], t))
    return pd.Series({t: i + 1 for i, t in enumerate(order)})


def season_table(
    df: pd.DataFrame,
    weeks: list[int] | None = None,
    lower_is_better: frozenset[str] | None = None,
) -> pd.DataFrame:
    """One row per team over `weeks` (default: completed weeks), best first.

    Columns: team_name, {stat...} (mean weekly totals), avg_rank, position, move,
    ap_w, ap_l, ap_t (season all-play record). `move` is 0 when there is only one week.
    """
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER
    if weeks is None:
        weeks = completed_weeks(df)
    cols = stat_columns(df)

    means = _season_means(df, weeks)
    ranks = _rank_table(means, lower_is_better)
    avg = ranks.mean(axis=1)
    pos = _positions(avg)

    if len(weeks) > 1:
        prev_means = _season_means(df, weeks[:-1])
        prev_pos = _positions(_rank_table(prev_means, lower_is_better).mean(axis=1))
        move = pos.index.map(lambda t: int(prev_pos.get(t, pos[t]) - pos[t]))
        move = pd.Series(list(move), index=pos.index)
    else:
        move = pd.Series(0, index=pos.index)

    ap = all_play(df, weeks, lower_is_better).groupby("team_name")[["w", "l", "t"]].sum()

    out = means.copy()
    out["avg_rank"] = avg
    out["position"] = pos
    out["move"] = move
    for k in ("w", "l", "t"):
        out[f"ap_{k}"] = ap[k].reindex(out.index).fillna(0).astype(int)
    out = out.reset_index().sort_values("position").reset_index(drop=True)
    return out[["team_name", *cols, "avg_rank", "position", "move", "ap_w", "ap_l", "ap_t"]]


def all_play(
    df: pd.DataFrame,
    weeks: list[int] | None = None,
    lower_is_better: frozenset[str] | None = None,
) -> pd.DataFrame:
    """Weekly all-play results: one row per (team, week) with columns w, l, t.

    A team's w + l + t in a week is the number of other teams that week.
    """
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER
    if weeks is None:
        weeks = completed_weeks(df)
    cols = stat_columns(df)
    # Vectorised over all team pairs: the per-cell loop this replaces took over a
    # second per call on a 12-team season and ran several times per Overview render.
    # NaN compares False both ways, so it ties, as in category_winner.
    lower = np.array([c in lower_is_better for c in cols])
    rows = []
    for week in weeks:
        wk = df[df["week"] == week]
        teams = list(wk["team_name"])
        vals = wk[cols].to_numpy(dtype=float, na_value=np.nan)
        a, b = vals[:, None, :], vals[None, :, :]
        a_beats = np.where(lower, a < b, a > b)
        b_beats = np.where(lower, b < a, b > a)
        diff = a_beats.sum(axis=2) - b_beats.sum(axis=2)
        np.fill_diagonal(diff, 0)
        off_diag = ~np.eye(len(teams), dtype=bool)
        wins = ((diff > 0) & off_diag).sum(axis=1)
        losses = ((diff < 0) & off_diag).sum(axis=1)
        ties = ((diff == 0) & off_diag).sum(axis=1)
        for i, name in enumerate(teams):
            rows.append({"team_name": name, "week": int(week),
                         "w": int(wins[i]), "l": int(losses[i]), "t": int(ties[i])})
    return pd.DataFrame(rows, columns=["team_name", "week", "w", "l", "t"])


def percentiles(
    table: pd.DataFrame,
    team: str,
    cols: list[str],
    lower_is_better: frozenset[str] | None = None,
) -> dict[str, float]:
    """Percentile (0-100) of `team` in each column of a season_table, among all teams.

    The share of the other teams it beats, ties counting half. NaN values are skipped.
    """
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER
    vals = table.set_index("team_name")
    out: dict[str, float] = {}
    for col in cols:
        mine = vals.at[team, col]
        others = vals[col].drop(team).dropna()
        if pd.isna(mine) or others.empty:
            out[col] = float("nan")
            continue
        if col in lower_is_better:
            beats, ties = (others > mine).sum(), (others == mine).sum()
        else:
            beats, ties = (others < mine).sum(), (others == mine).sum()
        out[col] = float((beats + 0.5 * ties) / len(others) * 100)
    return out


def all_play_position(table: pd.DataFrame, team: str) -> int:
    """`team`'s place (1 = best) by all-play win percentage, ties counting half a win."""
    games = table["ap_w"] + table["ap_l"] + table["ap_t"]
    pct = (table["ap_w"] + 0.5 * table["ap_t"]) / games.where(games > 0, 1)
    mine = pct[table["team_name"] == team].iloc[0]
    return int((pct > mine).sum()) + 1


def category_ranks(
    table: pd.DataFrame,
    team: str,
    cols: list[str],
    lower_is_better: frozenset[str] | None = None,
) -> dict[str, int]:
    """`team`'s league rank (1 = best, ties share the best rank) in each column of a
    season_table. Missing values rank last."""
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER
    vals = table.set_index("team_name")
    out: dict[str, int] = {}
    for col in cols:
        r = vals[col].rank(method="min", ascending=col in lower_is_better, na_option="bottom")
        out[col] = int(r[team])
    return out


def weekly_history(
    df: pd.DataFrame,
    team: str,
    weeks: list[int] | None = None,
    lower_is_better: frozenset[str] | None = None,
) -> list[dict]:
    """`team`'s week-by-week standing: one dict per week, oldest first.

    {"week", "position" (1 = best by that week's avg category rank), "ranks": {stat: rank}}.
    Ranks use method="min", as on the weekly Leaderboard. A week the team is missing
    from is skipped.
    """
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER
    if weeks is None:
        weeks = completed_weeks(df)
    cols = stat_columns(df)
    out = []
    for week in weeks:
        wk = df[df["week"] == week].set_index("team_name")
        if team not in wk.index:
            continue
        ranks = _rank_table(wk[cols], lower_is_better)
        avg = ranks.mean(axis=1)
        position = int((avg < avg[team]).sum()) + 1
        out.append({
            "week": int(week),
            "position": position,
            "ranks": {c: (int(ranks.at[team, c]) if ranks.at[team, c] == ranks.at[team, c] else None) for c in cols},
        })
    return out


def trend(values: list[float | None], recent: int = 4, threshold: float = 0.75) -> int:
    """Direction of a rank series (lower = better): +1 improving, -1 slipping, 0 flat.

    Compares the mean of the last `recent` values with the mean before them; a change
    under `threshold` places counts as flat. Needs at least recent + 1 values.
    """
    vals = [v for v in values if v is not None]
    if len(vals) <= recent:
        return 0
    before = sum(vals[:-recent]) / len(vals[:-recent])
    last = sum(vals[-recent:]) / recent
    diff = before - last
    if abs(diff) < threshold:
        return 0
    return 1 if diff > 0 else -1


def weak_categories(
    df: pd.DataFrame,
    team: str | None,
    cols: list[str],
    lower_is_better: frozenset[str] | None = None,
) -> list[str]:
    """`team`'s weak categories over the completed weeks: league rank in the bottom
    third, in `cols` order. Empty without a team or data. The Waiver Wire opens ranked
    on these (declutter audit, 2026-12-06); Projection's targets narrow them to the
    ones still in play this week."""
    if not team or df is None or df.empty:
        return []
    table = season_table(df, completed_weeks(df), lower_is_better)
    if team not in set(table["team_name"]):
        return []
    n = len(table)
    weak_from = -(-2 * n // 3)  # ceil(2n/3)
    ranks = category_ranks(table, team, cols, lower_is_better)
    return [c for c in cols if ranks.get(c, 0) >= weak_from > 0]
