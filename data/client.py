"""
Raw Yahoo Fantasy API calls.

All functions accept a requests.Session (from auth.oauth.get_session()) and
return plain Python structures — no Streamlit, no pandas, no disk cache here.
The one exception is an in-process memo of each league's stat categories
(see _categories_memo), which are fixed for a season.

API base: https://fantasysports.yahooapis.com/fantasy/v2
Responses: XML -> xmltodict -> dict. The single-item list gotcha (xmltodict
returns a dict instead of a list when @count == 1) is handled at this layer
so callers never see it.
"""

from __future__ import annotations

import json
import time

import xmltodict

BASE_URL = "https://fantasysports.yahooapis.com/fantasy/v2"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get(session, url: str, timeout: int = 15) -> dict:
    """
    GET a Yahoo API URL, parse the XML response to a dict.

    Raises requests.Timeout if the server doesn't respond within `timeout`
    seconds, preventing indefinite hangs on slow or inactive-league calls.
    """
    response = session.get(url, timeout=timeout)
    response.raise_for_status()
    # json.dumps/loads round-trip converts OrderedDicts from xmltodict to plain dicts
    return json.loads(json.dumps(xmltodict.parse(response.content)))


def _as_list(value) -> list:
    """
    Normalise a value that may be a dict or a list to always be a list.

    xmltodict collapses a collection with exactly one child element to a dict
    instead of a one-element list. Always call this before iterating over any
    collection that could theoretically have one item.
    """
    return value if isinstance(value, list) else [value]


def _coerce(value) -> float:
    """
    Coerce a raw stat value to float.
    '-' means the team/player had no activity in this period; treat as 0.
    None can appear when the API omits a value entirely; also treat as 0.
    """
    if value is None or value == "-":
        return 0.0
    return float(value)


def _is_rate_name(stat_name: str) -> bool:
    """GAA, SV% and other per-game rates (mirrors analysis.projection.is_rate_stat)."""
    lower = stat_name.lower()
    return "average" in lower or "percentage" in lower or "%" in stat_name


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _parse_weeks(league: dict) -> dict:
    """Week boundaries from a parsed /league/{key}/settings response."""
    return {
        "current_week": int(league["current_week"]),
        "start_week": int(league["start_week"]),
        "end_week": int(league["end_week"]),
    }


def _parse_roster_positions(league: dict) -> list[dict]:
    """[{"position", "count", "is_starting_position"}] from settings.roster_positions;
    empty when Yahoo leaves it out. is_starting_position is None when absent."""
    raw = (league.get("settings") or {}).get("roster_positions") or {}
    out = []
    for rp in _as_list(raw.get("roster_position", []) if isinstance(raw, dict) else raw):
        if not isinstance(rp, dict) or not rp.get("position"):
            continue
        out.append({
            "position": rp["position"],
            "count": int(rp["count"]) if str(rp.get("count", "")).isdigit() else 0,
            "is_starting_position": rp.get("is_starting_position"),
        })
    return out


# Stat names/abbreviations where a lower value is better (e.g. goalie "against" stats).
# Used as a heuristic when the Yahoo API does not provide sort_order information.
_LOWER_IS_BETTER_NAMES: frozenset[str] = frozenset({
    "Goals Against",
    "Goals Against Average",
    "GA",
    "GAA",
})


def _is_lower_better(stat_name: str, abbreviation: str) -> bool:
    """Return True if this stat should be ranked ascending (lower value = better)."""
    return stat_name in _LOWER_IS_BETTER_NAMES or abbreviation in _LOWER_IS_BETTER_NAMES


def _parse_categories(league: dict) -> list[dict]:
    """Stat category metadata from a parsed /league/{key}/settings response."""
    raw_stats = league["settings"]["stat_categories"]["stats"]["stat"]
    categories = []
    for stat in _as_list(raw_stats):
        # stat_position_type can be a single dict or a list when a stat applies
        # to multiple position types (e.g. Assists applies to skaters and goalies)
        pos_types = _as_list(stat["stat_position_types"]["stat_position_type"])
        is_display = any(
            p.get("is_only_display_stat", "0") == "1" for p in pos_types
        )
        name = stat["name"]
        abbr = stat["display_name"]
        # "P" (skaters) and/or "G" (goalies): Assists, for one, counts for both.
        # Live responses name the field "position_type"; older fixtures used
        # "stat_position_type". Accept either.
        position_types = [
            t for p in pos_types
            if (t := p.get("position_type") or p.get("stat_position_type"))
        ]
        categories.append({
            "stat_id": stat["stat_id"],
            "stat_name": name,
            "abbreviation": abbr,
            "stat_group": stat["group"],
            "is_enabled": not is_display,
            "lower_is_better": _is_lower_better(name, abbr),
            "position_types": position_types,
        })
    return categories


# league_key -> (fetched_at, categories). Stat categories are set before the
# season and don't change, so pages that need only them (Waiver Wire, the
# last-30 player fetch) skip the /settings call. Weeks are never served from
# here: current_week must stay live (docs/DECISIONS.md 2026-05-31). In memory
# only, per copy of the app (CLAUDE.md rule 5); a cold start refetches.
_CATEGORIES_TTL_SECONDS = 24 * 3600
_categories_memo: dict[str, tuple[float, list[dict]]] = {}


def _get_settings(session, league_key: str) -> dict:
    data = _get(session, f"{BASE_URL}/league/{league_key}/settings")
    league = data["fantasy_content"]["league"]
    _categories_memo[league_key] = (time.time(), _parse_categories(league))
    return league


def get_league_settings(session, league_key: str) -> dict:
    """
    Return week boundaries for the league: current_week, start_week, end_week.
    Use get_settings_and_categories() when the stat categories are needed too.
    """
    return _parse_weeks(_get_settings(session, league_key))


def get_stat_categories(session, league_key: str) -> list[dict]:
    """
    Return stat category metadata for the league.

    Each dict has: stat_id, stat_name, abbreviation, stat_group, is_enabled,
    lower_is_better.
    Non-scoring display stats (is_only_display_stat == '1') are included with
    is_enabled=False so callers can filter them out explicitly.

    Served from an in-process memo for up to a day after any /settings call.
    """
    hit = _categories_memo.get(league_key)
    if hit and time.time() - hit[0] < _CATEGORIES_TTL_SECONDS:
        return [dict(c) for c in hit[1]]
    return _parse_categories(_get_settings(session, league_key))


def get_settings_and_categories(
    session, league_key: str
) -> tuple[dict, list[dict]]:
    """
    Return league settings and stat categories from one /settings call.

    Returns:
        settings:   {current_week, start_week, end_week, roster_positions}
        categories: same list as get_stat_categories()
    roster_positions feeds the daily lineup fit (spec 051).
    """
    league = _get_settings(session, league_key)
    return {**_parse_weeks(league), "roster_positions": _parse_roster_positions(league)}, _parse_categories(league)


def get_teams(session, league_key: str) -> list[dict]:
    """Return a list of team dicts for the league."""
    data = _get(session, f"{BASE_URL}/league/{league_key}/teams")
    teams_data = data["fantasy_content"]["league"]["teams"]
    return [
        {
            "team_key": t["team_key"],
            "team_id": t["team_id"],
            "team_name": t["name"],
            "manager_name": t["managers"]["manager"]["nickname"],
        }
        for t in _as_list(teams_data["team"])
    ]


def get_all_teams_week_stats(
    session, league_key: str, week: int, stat_categories: list[dict]
) -> list[dict]:
    """
    Return stats for ALL teams in one API call using the teams collection.

    Endpoint: /league/{key}/teams/stats;type=week;week={w}
    One request covers every team, instead of one request per team.

    Returns a list of flat dicts:
        team_key, team_name, week, games_played, {stat_name...}
    Stat values are floats; '-' (no activity) is coerced to 0.0, except for
    rate stats (GAA, SV%), where it becomes NaN: a team whose goalies haven't
    played has no GAA, and 0.00 would rank it best in the league. Stats outside
    the enabled categories (display-only or unknown IDs) are ignored.
    """
    data = _get(
        session,
        f"{BASE_URL}/league/{league_key}/teams/stats;type=week;week={week}",
    )

    id_to_name = {
        cat["stat_id"]: cat["stat_name"]
        for cat in stat_categories
        if cat["is_enabled"]
    }

    teams_data = data["fantasy_content"]["league"]["teams"]
    rows = []
    for team in _as_list(teams_data["team"]):
        row: dict = {
            "team_key": team["team_key"],
            "team_name": team["name"],
            "week": week,
        }

        raw_stats = team["team_stats"]["stats"]["stat"]
        for stat in _as_list(raw_stats):
            stat_id = stat["stat_id"]
            value = stat["value"]

            if stat_id == "0":
                row["games_played"] = 0 if value in ("-", None) else int(value)
                continue

            if stat_id in id_to_name:
                name = id_to_name[stat_id]
                if value in ("-", None, "") and _is_rate_name(name):
                    row[name] = float("nan")
                else:
                    row[name] = _coerce(value)

        rows.append(row)

    return rows

