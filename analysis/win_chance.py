"""
Chance to win each category, and the week, from projected totals and the league's
weekly swing.

Pure Python/pandas; no API calls. Inputs are the matchups DataFrame (for the swing) and
the projected week totals the Projection page already computes.

How it works (docs/DECISIONS.md, "Win chance"):
1. Weekly swing per category: the standard deviation of teams' weekly totals around
   each team's own season mean, pooled across the league, over completed weeks.
2. The margin by Sunday is uncertain by sqrt(2) x swing (two teams vary independently),
   shrunk by sqrt(days left / 7): with fewer days to play, less can change.
3. Win chance = Phi(projected margin / that uncertainty).
4. Week win chance: categories are treated as independent coin flips with those
   chances; a normal approximation gives the chance of winning more categories than
   the opponent. Category chances count a tie as half, so the bar is half the
   categories (7 of 14), not "more than half" (7.5): an even matchup is 50 %.
"""

from __future__ import annotations

import math

import pandas as pd

from analysis.team_scores import LOWER_IS_BETTER, stat_columns

# Levels, best first: (key, lowest chance, icon, label). docs/design-system.md "Icons".
LEVELS: tuple[tuple[str, float, str, str], ...] = (
    ("safe", 0.85, "lock", "Safe"),
    ("likely", 0.65, "check", "Likely"),
    ("protect", 0.50, "shield", "Protect"),
    ("chase", 0.30, "chase", "Chase"),
    ("long", 0.0, "long", "Long shot"),
)


def phi(z: float) -> float:
    """Standard normal CDF."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def weekly_swing(df: pd.DataFrame, weeks: list[int]) -> dict[str, float]:
    """Pooled SD of weekly totals around each team's mean, per category.

    NaN weeks (a rate stat before any goalie played) are skipped. A category with
    fewer than two usable weeks per team gets NaN.
    """
    part = df[df["week"].isin(weeks)]
    out: dict[str, float] = {}
    for col in stat_columns(df):
        dev = part[col] - part.groupby("team_name")[col].transform("mean")
        counts = part.groupby("team_name")[col].count()
        dof = int((counts - 1).clip(lower=0).sum())
        if dof < 1:
            out[col] = float("nan")
            continue
        out[col] = float(math.sqrt((dev.dropna() ** 2).sum() / dof))
    return out


def category_chance(
    mine: float,
    theirs: float,
    swing: float,
    days_left: int,
    lower_is_better: bool = False,
) -> float | None:
    """Chance (0-1) that `mine` beats `theirs` by the end of the week.

    None when it can't be estimated (missing values or no swing). With no days
    left, the current leader has it (a tie is 0.5).
    """
    if any(v is None or v != v for v in (mine, theirs)):
        return None
    margin = (theirs - mine) if lower_is_better else (mine - theirs)
    if days_left <= 0:
        return 1.0 if margin > 0 else (0.0 if margin < 0 else 0.5)
    if swing is None or swing != swing or swing <= 0:
        return None
    sd = math.sqrt(2.0) * swing * math.sqrt(min(days_left, 7) / 7.0)
    return phi(margin / sd)


def week_chance(chances: list[float]) -> float | None:
    """Chance of winning the week (more categories than the opponent), from
    per-category chances. An even matchup gives 0.5."""
    ps = [p for p in chances if p is not None]
    if not ps or len(ps) != len(chances):
        return None
    n = len(ps)
    mean = sum(ps)
    var = sum(p * (1 - p) for p in ps)
    need = n / 2  # ties count half in each chance, so even is n/2 (not n//2 + 0.5)
    if var == 0:
        return 1.0 if mean > need else (0.0 if mean < need else 0.5)
    return phi((mean - need) / math.sqrt(var))


def level(p: float | None) -> dict | None:
    """The level for a win chance: {"key", "icon", "label"}, or None if unknown."""
    if p is None:
        return None
    for key, lo, icon, label in LEVELS:
        if p >= lo:
            return {"key": key, "icon": icon, "label": label}
    return None


def add_chances(
    comparison: list[dict],
    swing: dict[str, float],
    days_left: int,
    lower_is_better: frozenset[str] | None = None,
) -> float | None:
    """Annotate compare_projections() rows in place with `chance`, `level`, `gap_lo`,
    `gap_hi`, `gap_mid` (the likely margin as a z-scale position for the range bar),
    and return the week win chance.
    """
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER
    chances = []
    for r in comparison:
        cat = r["category"]
        p = category_chance(r["team_a"], r["team_b"], swing.get(cat), days_left, cat in lower_is_better)
        set_chance(r, p)
        chances.append(p)
    return week_chance(chances)


def set_chance(r: dict, p: float | None) -> None:
    """Put a category chance on a compare_projections() row: `chance`, `level`, and
    `gap` (the likely margin as a z-scale position for the range bar)."""
    r["chance"] = p
    r["level"] = level(p)
    # z = margin / uncertainty, clipped to +-3; the bar shows z +-1 (about 68 %).
    if p is None or p in (0.0, 1.0):
        z = 3.0 if p == 1.0 else (-3.0 if p == 0.0 else None)
    else:
        z = max(-3.0, min(3.0, _inv_phi(p)))
    if z is None:
        r["gap"] = None
    else:
        r["gap"] = {
            "mid": (z + 3) / 6 * 100,
            "lo": max(0.0, (z + 2) / 6 * 100),
            "hi": min(100.0, (z + 4) / 6 * 100),
        }


def _inv_phi(p: float) -> float:
    """Inverse normal CDF by bisection (p strictly between 0 and 1)."""
    lo, hi = -8.0, 8.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if phi(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# A pickup "moves" a category when it lifts it a level from Protect or below and
# raises the win chance by at least this much (a hair over a line doesn't count).
MOVE_MIN_GAIN = 0.05
_ORDER = {key: i for i, (key, *_rest) in enumerate(LEVELS)}  # 0 = safe (best)


def move_level(
    mine: float,
    theirs: float,
    add: float,
    swing: float,
    days_left: int,
    lower_is_better: bool = False,
) -> dict | None:
    """The level a category reaches if `add` is added to my projected total, when that
    is a move up from Protect or below by at least MOVE_MIN_GAIN; otherwise None.

    Lower-is-better stats (GAA) are rates, not sums, so a pickup can't simply be added:
    they never move.
    """
    if lower_is_better or add is None or add != add or add <= 0:
        return None
    p0 = category_chance(mine, theirs, swing, days_left)
    p1 = category_chance(mine + add, theirs, swing, days_left)
    if p0 is None or p1 is None or p0 >= LEVELS[1][1] or p1 - p0 < MOVE_MIN_GAIN:
        return None
    lv0, lv1 = level(p0), level(p1)
    if _ORDER[lv1["key"]] < _ORDER[lv0["key"]]:
        return lv1
    return None
