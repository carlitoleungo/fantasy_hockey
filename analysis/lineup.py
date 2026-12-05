"""
Daily lineup fit (spec 051): on a night with more of my players playing than I have
active slots, some of them sit and score nothing. Yahoo lineups are daily (set until
each player's game starts; Carlin, 2026-12-05), so a projection should count only the
games a player would actually be in the lineup for.

Each night, the players whose teams play fill the league's starting slots (C, LW, RW,
D, G, and any Util / F / W slots), best projected value first. Filling a transversal
matroid greedily by value, with an augmenting path to re-seat players already placed,
gives the best lineup the slots allow (it assumes the manager sets it well).

Pure Python, no I/O. Teams are compared through `team_of`, which maps a roster's team
abbreviation to the one the nightly slate uses (the web layer passes
data.schedule.to_nhl_abbr).
"""

from __future__ import annotations

from collections.abc import Callable

from analysis.projection import is_goalie, is_out, is_rate_stat, start_share

# Slots that don't score: bench and the injury / not-active slots.
NON_STARTING = frozenset({"BN", "IR", "IR+", "IL", "IL+", "NA"})
FORWARDS = frozenset({"C", "LW", "RW"})


def starting_slots(roster_positions: list[dict]) -> dict[str, int]:
    """{slot: count} for the starting slots in a league's roster positions
    ([{"position", "count", "is_starting_position"?}], as data.client parses them)."""
    out: dict[str, int] = {}
    for rp in roster_positions or []:
        pos = rp.get("position") or ""
        if not pos or pos in NON_STARTING or str(rp.get("is_starting_position", "1")) == "0":
            continue
        out[pos] = out.get(pos, 0) + int(rp.get("count") or 0)
    return {k: v for k, v in out.items() if v > 0}


def eligible_slots(player: dict, slots: dict[str, int]) -> list[str]:
    """The starting slots this player can fill, specific positions first."""
    positions = [p.strip() for p in (player.get("display_position") or "").split(",") if p.strip()]
    if is_goalie(player):
        return ["G"] if "G" in slots else []
    out = [p for p in positions if p in slots and p != "G"]
    if "W" in slots and {"LW", "RW"} & set(positions):
        out.append("W")
    if "F" in slots and FORWARDS & set(positions):
        out.append("F")
    if "Util" in slots:
        out.append("Util")
    return out


def _values(roster: list[dict], lastmonth_stats: dict[str, dict], stats: list[str],
            team_games_lastmonth: dict[str, int] | None) -> dict[str, float]:
    """One number per player for who starts: skaters by the sum of their per-game
    pace over the counting stats, each scaled by the roster's average for that stat;
    goalies by start share (they only compete with goalies)."""
    counting = [s for s in stats if not is_rate_stat(s)]
    per_game: dict[str, dict[str, float]] = {}
    for p in roster:
        lm = lastmonth_stats.get(p["player_key"], {})
        gp = lm.get("games_played", 0) or 0
        if gp > 0 and not is_goalie(p):
            per_game[p["player_key"]] = {s: (lm.get(s, 0.0) or 0.0) / gp for s in counting}
    means = {}
    for s in counting:
        vals = [v[s] for v in per_game.values() if v[s] > 0]
        means[s] = sum(vals) / len(vals) if vals else 0.0
    out = {}
    for p in roster:
        key = p["player_key"]
        if is_goalie(p):
            lm = lastmonth_stats.get(key, {})
            gp = lm.get("games_played", 0) or 0
            out[key] = start_share(p, gp, team_games_lastmonth) if gp > 0 else 0.0
        else:
            pg = per_game.get(key, {})
            out[key] = sum(pg.get(s, 0.0) / means[s] for s in counting if means[s] > 0)
    return out


def _seat(night_players: list[dict], slots: dict[str, int], value: dict[str, float]) -> set[str]:
    """Player keys in the best lineup for one night."""
    seats = [(slot, i) for slot, n in slots.items() for i in range(n)]
    taken: dict[tuple[str, int], str] = {}
    options = {p["player_key"]: [s for s in seats if s[0] in p["_slots"]] for p in night_players}

    def place(key: str, seen: set) -> bool:
        for seat in options[key]:
            if seat in seen:
                continue
            seen.add(seat)
            if seat not in taken or place(taken[seat], seen):
                taken[seat] = key
                return True
        return False

    for p in sorted(night_players, key=lambda p: -value.get(p["player_key"], 0.0)):
        place(p["player_key"], set())
    return set(taken.values())


def fit_days(
    roster: list[dict],
    lastmonth_stats: dict[str, dict],
    nights: dict[str, list[str]],
    slots: dict[str, int],
    stats: list[str],
    *,
    team_games_lastmonth: dict[str, int] | None = None,
    skip_day_to_day: bool = False,
    team_of: Callable[[str], str] = lambda a: a,
) -> dict[str, list[str]]:
    """{player_key: sorted nights ("YYYY-MM-DD") he'd be in the lineup} for every
    player who can score (not ruled out, has played). `nights` is the slate,
    {date: [teams playing]}, for the days still to project."""
    live = []
    for p in roster:
        if is_out(p, skip_day_to_day):
            continue
        if (lastmonth_stats.get(p["player_key"], {}).get("games_played", 0) or 0) <= 0:
            continue
        live.append({**p, "_slots": eligible_slots(p, slots)})
    value = _values(live, lastmonth_stats, stats, team_games_lastmonth)
    out: dict[str, list[str]] = {p["player_key"]: [] for p in live}
    for night in sorted(nights):
        playing = set(nights[night])
        here = [p for p in live if team_of(p.get("team_abbr", "")) in playing]
        if not here:
            continue
        for key in _seat(here, slots, value):
            out[key].append(night)
    return out


def fit_games(roster: list[dict], lastmonth_stats: dict[str, dict], lineup: dict | None, stats: list[str],
              *, team_games_lastmonth: dict[str, int] | None = None,
              skip_day_to_day: bool = False,
              games_remaining: dict[str, int] | None = None) -> dict[str, int] | None:
    """{player_key: games in the lineup} for `lineup` = {"nights", "slots", "team_of"},
    or None when there's no lineup to fit (unknown slots): callers then count every
    team game, the old way. With `games_remaining` ({team: games left}), a count
    never exceeds his team's games, should the two schedules disagree."""
    if not lineup or not lineup.get("slots"):
        return None
    days = fit_days(roster, lastmonth_stats, lineup.get("nights") or {}, lineup["slots"], stats,
                    team_games_lastmonth=team_games_lastmonth, skip_day_to_day=skip_day_to_day,
                    team_of=lineup.get("team_of") or (lambda a: a))
    out = {k: len(v) for k, v in days.items()}
    if games_remaining is not None:
        team = {p["player_key"]: p.get("team_abbr", "") for p in roster}
        out = {k: min(n, int(games_remaining.get(team.get(k, ""), 0) or 0)) for k, n in out.items()}
    return out
