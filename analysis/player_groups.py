"""
Player groups (skaters vs goalies) and which players and categories belong to each.

Rankings only make sense within one group: a goalie has no Hits and a skater no Wins,
so the Waiver Wire ranks one group at a time. Groups are keyed by Yahoo's position
type ("P" skaters, "G" goalies in hockey), so another sport only needs its own GROUPS.

Pure Python/pandas; no framework imports.
"""

from __future__ import annotations

import pandas as pd

# (position type, label, positions), first is the default. Yahoo's position types.
GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("P", "Skaters", ("C", "LW", "RW", "D")),
    ("G", "Goalies", ("G",)),
)
DEFAULT_GROUP = GROUPS[0][0]
_GOALIE_POSITIONS = frozenset({"G"})

# Categories that are mostly luck week to week, so never suggested as ones to chase
# (Carlin, 2026-12-06: "shutouts are almost random"). Still pickable by hand.
RANDOM_CATEGORIES = frozenset({"Shutouts"})

# Yahoo statuses for players who aren't on an active NHL roster: NA ("Not Active",
# minors or unsigned) and IR-NR (injured, non-roster). Hidden from the Waiver Wire.
NOT_ACTIVE_STATUSES = frozenset({"NA", "IR-NR"})


def group_of_category(cat: dict) -> str:
    """The group a category is ranked in. A category Yahoo counts for both (goalie
    Assists in some leagues) belongs to skaters; the stat group is the fallback."""
    types = cat.get("position_types") or []
    if types:
        return "P" if "P" in types else types[0]
    return "G" if cat.get("stat_group") == "goaltending" else "P"


def category_groups(categories: list[dict]) -> dict[str, str]:
    """{stat_name: group} for the enabled categories."""
    return {c["stat_name"]: group_of_category(c) for c in categories if c.get("is_enabled")}


def normalise_group(group: str | None) -> str:
    codes = {g[0] for g in GROUPS}
    return group if group in codes else DEFAULT_GROUP


def group_of_position(display_position: str | None) -> str:
    """"G" for a goalie, "P" for anyone else (display_position is composite, "C,LW")."""
    return "G" if _GOALIE_POSITIONS & set(str(display_position or "").split(",")) else "P"


def in_group(df: pd.DataFrame, group: str) -> pd.DataFrame:
    """Rows of df whose players belong to group."""
    if df.empty or "display_position" not in df.columns:
        return df
    mask = df["display_position"].map(group_of_position) == group
    return df[mask].reset_index(drop=True)


def active_only(df: pd.DataFrame) -> pd.DataFrame:
    """Drop players who aren't on an active roster (NOT_ACTIVE_STATUSES)."""
    if df.empty or "status" not in df.columns:
        return df
    return df[~df["status"].fillna("").isin(NOT_ACTIVE_STATUSES)].reset_index(drop=True)


def suggestable(categories: list[str]) -> list[str]:
    """Categories worth suggesting as pickup targets: drops RANDOM_CATEGORIES."""
    return [c for c in categories if c not in RANDOM_CATEGORIES]


def default_group(stats: list[str], groups: dict[str, str]) -> str:
    """The group to open on: the first group any of `stats` belongs to, in GROUPS order."""
    present = {groups.get(s) for s in stats}
    for code, _label, _pos in GROUPS:
        if code in present:
            return code
    return DEFAULT_GROUP
