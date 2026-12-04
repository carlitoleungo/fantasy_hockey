"""
Off-nights: nights in a fantasy week when fewer than half the NHL's teams play.

On those nights most managers have empty active slots, so a pickup whose games
land there is more likely to actually be started (owner's definition, 2026-07-23).

Pure functions over a nightly slate, {"YYYY-MM-DD": [team_abbr, ...]}, as built by
data.schedule. No I/O, no pandas.
"""

from __future__ import annotations

from datetime import date, timedelta


def off_nights(
    slate: dict[str, list[str]],
    week_start: date,
    week_end: date,
    total_teams: int | None = None,
) -> list[str]:
    """
    Sorted "YYYY-MM-DD" dates in [week_start, week_end] when fewer than half the
    league's teams have a game: teams_playing * 2 < total_teams. Exactly half is
    a normal night. A date with no slate entry (no games) is an off-night.

    total_teams defaults to the number of distinct teams anywhere in the slate,
    so the threshold follows the league's size rather than a hardcoded count.
    Pass the full week's slate (finished games included) so a night that has
    already been played is still judged on everyone who played it.
    """
    if total_teams is None:
        total_teams = len({t for teams in slate.values() for t in teams})
    result = []
    day = week_start
    while day <= week_end:
        key = day.isoformat()
        playing = len(set(slate.get(key, [])))
        # With no games anywhere (an empty slate), every night is quiet.
        if playing == 0 or playing * 2 < total_teams:
            result.append(key)
        day += timedelta(days=1)
    return result


def off_night_games(team_abbr: str, slate: dict[str, list[str]], nights: list[str]) -> int:
    """How many of the given off-nights the team plays on in this slate (0 if absent)."""
    return sum(1 for night in nights if team_abbr in slate.get(night, []))


def week_strip(
    team_abbr: str,
    slate: dict[str, list[str]],
    nights: list[str],
    week_start: date,
    week_end: date,
    today: date,
) -> list[dict]:
    """One dict per day of the fantasy week, for the Waiver Wire week strip.

    `team_abbr` is NHL style; `slate` is the full week (finished games included), so
    days already played still show their games. Keys: "date" (ISO), "letter"
    (M T W T F S S), "game", "off" (a game on an off-night), "past", "today".
    """
    days = []
    d = week_start
    while d <= week_end:
        iso = d.isoformat()
        game = team_abbr in slate.get(iso, [])
        days.append({
            "date": iso,
            "letter": "MTWTFSS"[d.weekday()],
            "game": game,
            "off": game and iso in nights,
            "past": d < today,
            "today": d == today,
        })
        d += timedelta(days=1)
    return days
