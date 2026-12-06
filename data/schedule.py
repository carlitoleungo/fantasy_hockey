"""
Fetch remaining NHL games for a set of teams within a date range.

Uses the public NHL schedule API — no authentication required.
"""
from __future__ import annotations

import time
from datetime import date, timedelta

import requests

NHL_SCHEDULE_BASE = "https://api-web.nhle.com/v1/schedule"

# Game states that mean the game is already finished — don't count these
_FINAL_STATES = frozenset({"FINAL", "OFF", "CRIT"})

# Only regular season (2) and playoff (3) games count; skip preseason (1)
_COUNTED_GAME_TYPES = frozenset({2, 3})

# Yahoo Fantasy uses 2-letter abbreviations for some teams; the NHL API uses 3-letter codes.
# Map Yahoo abbrs → NHL API abbrs before querying, then map results back.
_YAHOO_TO_NHL: dict[str, str] = {
    "LA": "LAK",   # Los Angeles Kings
    "NJ": "NJD",   # New Jersey Devils
    "SJ": "SJS",   # San Jose Sharks
    "TB": "TBL",   # Tampa Bay Lightning
}


# url -> (fetched_at, response). The NHL schedule is the same for every league
# and user, so one process-wide memo serves them all. Ten minutes keeps game
# states (scheduled / live / final) fresh enough for "games left" counts.
_SCHEDULE_TTL_SECONDS = 600
_schedule_memo: dict[str, tuple[float, dict]] = {}


def _nhl_get(url: str) -> dict:
    """Plain HTTP GET — the NHL public API requires no auth."""
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return response.json()


def _schedule_get(url: str) -> dict:
    """_nhl_get through the shared in-process memo."""
    hit = _schedule_memo.get(url)
    if hit and time.time() - hit[0] < _SCHEDULE_TTL_SECONDS:
        return hit[1]
    data = _nhl_get(url)
    _schedule_memo[url] = (time.time(), data)
    return data


def to_nhl_abbr(yahoo_abbr: str) -> str:
    """Map a Yahoo team abbr to the NHL API's 3-letter code; unknown abbrs pass through."""
    return _YAHOO_TO_NHL.get(yahoo_abbr, yahoo_abbr)


def _fetch_games(from_date: date, to_date: date) -> list[dict]:
    """
    Every regular-season and playoff game dated within [from_date, to_date].

    One NHL call covers ~7 days from the requested date; each further 7 days of
    range adds one call. Games are de-duplicated by id.

    Returns [{"date": "YYYY-MM-DD", "teams": (away, home), "finished": bool}],
    with NHL 3-letter abbrs. "finished" means the game is in _FINAL_STATES;
    LIVE games are not finished.
    """
    fetch_dates = [from_date + timedelta(days=7 * k) for k in range((to_date - from_date).days // 7 + 1)]

    seen_game_ids: set[int] = set()
    games: list[dict] = []
    for fetch_date in fetch_dates:
        data = _schedule_get(f"{NHL_SCHEDULE_BASE}/{fetch_date.isoformat()}")
        for day in data.get("gameWeek", []):
            game_date_str = day.get("date", "")
            if not game_date_str:
                continue
            game_date = date.fromisoformat(game_date_str)
            if game_date < from_date or game_date > to_date:
                continue
            for game in day.get("games", []):
                game_id = game.get("id")
                if game_id is not None and game_id in seen_game_ids:
                    continue
                if game_id is not None:
                    seen_game_ids.add(game_id)
                if game.get("gameType") not in _COUNTED_GAME_TYPES:
                    continue
                teams = tuple(
                    game.get(side, {}).get("abbrev", "") for side in ("awayTeam", "homeTeam")
                )
                games.append({
                    "date": game_date_str,
                    "teams": teams,
                    "finished": game.get("gameState") in _FINAL_STATES,
                })
    return games


def slate_from_games(games: list[dict], include_finished: bool = False) -> dict[str, list[str]]:
    """{date: sorted NHL abbrs playing that night}; dates with no games are absent."""
    slate: dict[str, set[str]] = {}
    for game in games:
        if game["finished"] and not include_finished:
            continue
        slate.setdefault(game["date"], set()).update(t for t in game["teams"] if t)
    return {d: sorted(teams) for d, teams in sorted(slate.items())}


def get_nightly_slate(
    from_date: date, to_date: date, include_finished: bool = False
) -> dict[str, list[str]]:
    """
    The whole league's slate, {"YYYY-MM-DD": [nhl_abbr, ...]}, for each date in
    range with at least one game. By default only games not yet finished count,
    the same filter as get_remaining_games; include_finished=True gives the full
    week, which is what deciding whether a night is busy needs.
    """
    return slate_from_games(_fetch_games(from_date, to_date), include_finished)


def get_week_slates(from_date: date, to_date: date) -> dict[str, dict[str, list[str]]]:
    """
    Both slates from one fetch: {"full": every game, "remaining": not yet finished}.
    For pages that need off-nights (judged on the full week) and games left.
    """
    games = _fetch_games(from_date, to_date)
    return {
        "full": slate_from_games(games, include_finished=True),
        "remaining": slate_from_games(games),
    }


def get_remaining_games(
    team_abbrs: list[str],
    from_date: date,
    to_date: date,
) -> dict[str, int]:
    """
    Count remaining NHL games for each team within [from_date, to_date].

    A game counts as "remaining" if:
    - Its date falls within the range (inclusive)
    - Its gameState is NOT in _FINAL_STATES (not yet finished)
    - It is a regular season or playoff game (not preseason)
    - LIVE games are counted (in progress, stats not yet final)

    Args:
        team_abbrs: team abbreviations to track, Yahoo or NHL style (e.g. ["EDM", "NJ"])
        from_date:  First date to include, typically today
        to_date:    Last date to include, typically the fantasy week end date

    Returns:
        {team_abbr: count} — every input abbr is present; value is 0 if no games
    """
    return count_games(team_abbrs, get_nightly_slate(from_date, to_date))


def get_team_games_lastmonth(team_abbrs: list[str], today: date) -> dict[str, int]:
    """
    NHL games each team played in the 30 days before `today`: the window of Yahoo's
    "lastmonth" stats. Goalie start shares divide by it. NHL API only (about five
    schedule calls, memoised like the rest), no Yahoo calls.
    """
    slate = get_nightly_slate(today - timedelta(days=30), today - timedelta(days=1), include_finished=True)
    return count_games(team_abbrs, slate)


def get_goalie_schedule_context(
    team_abbrs: list[str], week_start: date, today: date
) -> tuple[dict[str, int], dict[str, int]]:
    """
    (team games in the last-30 window, team games already played this week) for the
    projection's goalie start shares and banked GAA/SV% weight. NHL API only.

    On an NHL API failure both are empty, and the projection falls back to counting
    every team game for goalies and ignoring the banked rate.
    """
    try:
        lastmonth = get_team_games_lastmonth(team_abbrs, today)
        played: dict[str, int] = {a: 0 for a in team_abbrs}
        if today > week_start:
            slate = get_nightly_slate(week_start, today - timedelta(days=1), include_finished=True)
            played = count_games(team_abbrs, slate)
        return lastmonth, played
    except requests.RequestException:
        return {}, {}


def get_week_slate(from_date: date, to_date: date) -> dict[str, list[str]]:
    """Every game of the week, finished ones included, for the Projection roster's week
    strips. Empty if the NHL API can't be reached: the strips are then left out."""
    try:
        return get_nightly_slate(from_date, to_date, include_finished=True)
    except requests.RequestException:
        return {}


def get_lineup_nights(from_date: date, to_date: date) -> dict[str, list[str]]:
    """The slate of games still to play in [from_date, to_date], for the daily lineup
    fit (spec 051). Empty if the NHL API can't be reached: projections then count
    every team game, as before."""
    try:
        return get_nightly_slate(from_date, to_date)
    except requests.RequestException:
        return {}


def count_games(team_abbrs: list[str], slate: dict[str, list[str]]) -> dict[str, int]:
    """{abbr: number of slate nights the team plays}, keyed by the input (Yahoo) abbrs."""
    return {
        abbr: sum(1 for teams in slate.values() if to_nhl_abbr(abbr) in teams)
        for abbr in team_abbrs
    }
