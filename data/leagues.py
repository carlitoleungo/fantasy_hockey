"""
Fetch the authenticated user's Yahoo Fantasy hockey games and leagues.

Used by the home page's league picker and for the league name in the nav.
All results are plain Python lists of dicts — no pandas, no cache.

The Yahoo endpoint returns all fantasy games the user participates in across
all sports. get_user_hockey_leagues() filters to NHL (code == "nhl") and
flattens across seasons so the caller gets a single ranked list.
"""

from __future__ import annotations

from data.client import BASE_URL, _as_list, _get

# league_key -> league name. Names are the same for every member of a league and
# rarely change, so one process-wide memo saves the nav label a Yahoo call on
# every page. Filled by get_user_hockey_leagues() (the league picker) and by
# get_league_name() on a miss, e.g. after a restart.
_league_names: dict[str, str] = {}


def get_games(session) -> list[dict]:
    """
    Return all Yahoo Fantasy games the current user is enrolled in.

    Each dict has: game_key, game_code, season.
    Results are sorted by season descending (most recent first).
    """
    data = _get(session, f"{BASE_URL}/users;use_login=1/games/teams")
    raw_games = data["fantasy_content"]["users"]["user"]["games"]["game"]
    games = [
        {
            "game_key": g["game_key"],
            "game_code": g["code"],
            "season": g["season"],
        }
        for g in _as_list(raw_games)
    ]
    return sorted(games, key=lambda g: g["season"], reverse=True)


def get_leagues(session, game_key: str) -> list[dict]:
    """
    Return all leagues the current user is enrolled in for a given game.

    Each dict has: league_key, league_id, league_name, scoring_type,
    start_week, start_date, end_date, num_teams, current_week.
    num_teams and current_week are None when Yahoo leaves them out (they come
    with the same response, so showing them costs no extra call).
    """
    data = _get(
        session,
        f"{BASE_URL}/users;use_login=1/games;game_keys={game_key}/leagues",
    )
    leagues_data = (
        data["fantasy_content"]["users"]["user"]["games"]["game"]["leagues"]
    )
    return [
        {
            "league_key": league["league_key"],
            "league_id": league["league_id"],
            "league_name": league["name"],
            "scoring_type": league["scoring_type"],
            "start_week": league["start_week"],
            "start_date": league["start_date"],
            "end_date": league["end_date"],
            "num_teams": _int_or_none(league.get("num_teams")),
            "current_week": _int_or_none(league.get("current_week")),
        }
        for league in _as_list(leagues_data["league"])
    ]


def _int_or_none(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def get_user_hockey_leagues(session) -> list[dict]:
    """
    Return all NHL fantasy leagues for the current user, most recent first.

    Calls get_games() filtered to NHL, then get_leagues() for each game key.
    Each returned dict has all fields from get_leagues() plus a 'season' key
    so the UI can show e.g. "2024 — My League".
    """
    games = get_games(session)
    nhl_games = [g for g in games if g["game_code"] == "nhl"]

    all_leagues = []
    for game in nhl_games:
        for league in get_leagues(session, game["game_key"]):
            all_leagues.append({**league, "season": game["season"]})
    _league_names.update({lg["league_key"]: lg["league_name"] for lg in all_leagues})
    return all_leagues


def get_league_name(session, league_key: str) -> str:
    """
    Return a league's name, calling Yahoo (one /league/{key} request) only when
    it isn't already known from the league picker or an earlier call.
    """
    name = _league_names.get(league_key)
    if name is None:
        data = _get(session, f"{BASE_URL}/league/{league_key}")
        name = data["fantasy_content"]["league"]["name"]
        _league_names[league_key] = name
    return name


def get_my_team_keys(session) -> dict[str, str]:
    """
    Return {league_key: team_key} for the signed-in user's NHL teams, every season.

    One call: /users;use_login=1/games;game_codes=nhl/teams lists only the
    user's own teams. A team key is "{league_key}.t.{n}", so the league comes
    from the key itself.
    """
    data = _get(session, f"{BASE_URL}/users;use_login=1/games;game_codes=nhl/teams")
    games = data["fantasy_content"]["users"]["user"].get("games") or {}
    result: dict[str, str] = {}
    for game in _as_list(games.get("game") or []):
        teams = (game.get("teams") or {}).get("team") or []
        for team in _as_list(teams):
            team_key = team["team_key"]
            league_key = team_key.rsplit(".t.", 1)[0]
            result[league_key] = team_key
    return result
