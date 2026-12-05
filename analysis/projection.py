"""
Project final weekly stats for a fantasy team.

Given current week-to-date stats, a roster with last-30-day per-player stats,
and remaining NHL games per team, compute projected final totals for the week.

All functions are pure Python — no Streamlit, no API calls, no cache I/O.
"""
from __future__ import annotations

from analysis.team_scores import LOWER_IS_BETTER, category_winner


_RATE_STAT_ABBRS: frozenset[str] = frozenset({"GAA", "SV%", "GSAA"})


def is_rate_stat(name: str) -> bool:
    """Return True for stats that are already a per-game rate (e.g. GAA, SV%)."""
    if name in _RATE_STAT_ABBRS:
        return True
    lower = name.lower()
    return "average" in lower or "percentage" in lower or "%" in lower


# A category whose projected totals differ by less than this share of the larger total is
# "close": still winnable with a roster move. A guess to tune (docs/design-system.md).
CLOSE_MARGIN = 0.10


# Yahoo player statuses that mean the player will not play this week: injured
# reserve, out, not active (minors) and suspended. Such players count for nothing
# in a projection, wherever they sit on the roster. Day-to-day (DTD) and
# game-time decision (GTD) players still count in full; the page shows their tag.
OUT_STATUSES = frozenset({"IR", "IR-LT", "IR-NR", "O", "NA", "SUSP"})


# Day-to-day and game-time-decision players may or may not play. The Projection
# page lets the manager count them or leave them out, for both teams at once.
DAY_TO_DAY_STATUSES = frozenset({"DTD", "GTD"})


def is_out(player: dict, skip_day_to_day: bool = False) -> bool:
    """True if the player's Yahoo status rules them out of this week's projection.

    Players in an IR roster slot (on_ir) score nothing whatever their status.
    With skip_day_to_day, DTD/GTD players are left out too.
    """
    if player.get("on_ir"):
        return True
    status = player.get("status") or ""
    return status in OUT_STATUSES or (skip_day_to_day and status in DAY_TO_DAY_STATUSES)


def is_day_to_day(player: dict) -> bool:
    return (player.get("status") or "") in DAY_TO_DAY_STATUSES


def lead_margin(a: float, b: float) -> float:
    """Relative gap between two projected totals: |a - b| / max(|a|, |b|), in 0..1.

    0.0 when both are zero. Direction-free, so it works the same for lower-is-better stats.
    """
    biggest = max(abs(a), abs(b))
    if biggest == 0:
        return 0.0
    return abs(a - b) / biggest


def is_goalie(player: dict) -> bool:
    """True for a roster player whose Yahoo display position includes G."""
    return "G" in (player.get("display_position") or "").split(",")


def start_share(player: dict, gp: int, team_games_lastmonth: dict[str, int] | None) -> float:
    """Share of his team's games a player plays: 1.0 for skaters. For a goalie, his
    last-30 games played over his team's games in the same window, so a 1B who
    started half the games projects half the starts (docs/DECISIONS.md, "Goalie starts").
    1.0 when the team count is unknown."""
    if not is_goalie(player) or not team_games_lastmonth:
        return 1.0
    team_games = team_games_lastmonth.get(player.get("team_abbr", ""), 0)
    if team_games <= 0:
        return 1.0
    return min(1.0, gp / team_games)


def project_team_stats(
    current_stats: dict[str, float],
    roster: list[dict],
    lastmonth_stats: dict[str, dict],
    games_remaining: dict[str, int],
    stat_categories: list[dict],
    skip_day_to_day: bool = False,
    team_games_lastmonth: dict[str, int] | None = None,
    games_played_week: dict[str, int] | None = None,
    lineup: dict | None = None,
) -> dict[str, float]:
    """
    Compute projected final stats for a team for the current week.

    Counting stats:
        projected = current + Σ_players per_game × start_share × remaining_games
    Skaters have a start share of 1; a goalie's is his last-30 games played over his
    team's games in that window (start_share).

    Rate stats (GAA, SV%): a weighted average of the banked week-to-date rate and
    each goalie's last-30 rate, weighted by expected starts. The banked rate weighs
    as many starts as the roster's goalies are expected to have made already
    (start share × team games played so far this week).

    Players with games_played == 0, or an OUT_STATUSES status (injured reserve,
    out, not active, suspended) contribute nothing.

    Args:
        current_stats:        {stat_name: current_value} for the team's week so far
        roster:               list of {player_key, team_abbr, display_position, ...}
        lastmonth_stats:      {player_key: {stat_name: float, games_played: int}}
        games_remaining:      {team_abbr: remaining_game_count}
        stat_categories:      list of {stat_id, stat_name, is_enabled, ...}
        skip_day_to_day:      also leave out DTD/GTD players
        team_games_lastmonth: {team_abbr: NHL games in the last-30 window}; without
                              it goalies count every team game (the old behaviour)
        games_played_week:    {team_abbr: NHL games already played this week}; without
                              it the banked rate stat is not blended in
        lineup:               {"nights", "slots", "team_of"} for the daily lineup fit
                              (analysis.lineup, spec 051): a player counts only the
                              nights he'd be in the lineup. Without it, every team game.

    Returns:
        {stat_name: projected_total} for each enabled category
    """
    enabled = [c["stat_name"] for c in stat_categories if c["is_enabled"]]
    projected = {stat: float(current_stats.get(stat, 0.0)) for stat in enabled}

    # Rate stats (GAA, SV%) need a weighted average, not a sum.
    # Accumulate numerator (rate × weight) and total weight separately.
    rate_numerator: dict[str, float] = {s: 0.0 for s in enabled if is_rate_stat(s)}
    rate_weight: dict[str, float] = {s: 0.0 for s in enabled if is_rate_stat(s)}
    banked_weight = 0.0  # expected goalie starts already behind the banked rate

    from analysis.lineup import fit_games  # analysis.lineup imports this module
    fitted = fit_games(roster, lastmonth_stats, lineup, enabled,
                       team_games_lastmonth=team_games_lastmonth, skip_day_to_day=skip_day_to_day,
                       games_remaining=games_remaining)

    for player in roster:
        if is_out(player, skip_day_to_day):
            continue
        lm = lastmonth_stats.get(player["player_key"], {})
        gp = lm.get("games_played", 0)
        if gp == 0:
            continue
        share = start_share(player, gp, team_games_lastmonth)
        if is_goalie(player) and games_played_week:
            banked_weight += share * games_played_week.get(player["team_abbr"], 0)
        remaining = (fitted.get(player["player_key"], 0) if fitted is not None
                     else games_remaining.get(player["team_abbr"], 0))
        if remaining == 0:
            continue

        for stat in enabled:
            if stat in rate_numerator:
                rate = lm.get(stat, 0.0)
                if rate != 0.0:  # skip players with no data for this rate stat
                    rate_numerator[stat] += rate * share * remaining
                    rate_weight[stat] += share * remaining
            else:
                per_game = lm.get(stat, 0.0) / gp
                projected[stat] += per_game * share * remaining

    # Resolve rate stats: the banked rate (when goalies have played) blended with
    # the goalies' last-30 rates. With neither, leave the current value unchanged.
    for stat in rate_numerator:
        num, weight = rate_numerator[stat], rate_weight[stat]
        banked = projected[stat]
        if banked_weight > 0 and banked == banked:  # NaN: no goalie has played yet
            num += banked * banked_weight
            weight += banked_weight
        if weight > 0:
            projected[stat] = num / weight

    return projected


def compare_projections(
    team_a: dict[str, float],
    team_b: dict[str, float],
    stat_categories: list[dict],
    lower_is_better: frozenset[str] | None = None,
) -> list[dict]:
    """
    Compare two teams' projected stats and determine a winner per category.

    Args:
        team_a, team_b:   projected stat dicts from project_team_stats()
        stat_categories:  list of {stat_id, stat_name, is_enabled, ...}
        skip_day_to_day:  also leave out DTD/GTD players
        lower_is_better:  stat names where lower value wins; defaults to LOWER_IS_BETTER

    Returns:
        list of {
            "category": str,
            "team_a":   float,
            "team_b":   float,
            "winner":   "team_a" | "team_b" | "Tie",
            "margin":   float,   # lead_margin(team_a, team_b)
            "close":    bool,    # not a tie, and margin < CLOSE_MARGIN
        }
    """
    if lower_is_better is None:
        lower_is_better = LOWER_IS_BETTER

    enabled = [c["stat_name"] for c in stat_categories if c["is_enabled"]]
    rows = []

    for stat in enabled:
        a_val = team_a.get(stat, 0.0)
        b_val = team_b.get(stat, 0.0)

        outcome = category_winner(a_val, b_val, stat in lower_is_better)
        winner = {"a": "team_a", "b": "team_b", "tie": "Tie"}[outcome]

        margin = lead_margin(a_val, b_val)
        rows.append({
            "category": stat,
            "team_a": a_val,
            "team_b": b_val,
            "winner": winner,
            "margin": margin,
            "close": winner != "Tie" and margin < CLOSE_MARGIN,
        })

    return rows
