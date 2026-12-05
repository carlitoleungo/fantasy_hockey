"""Season and last-season player totals for projected pace (spec 050), live and demo.

The web layer owns this because it mixes the Yahoo client with data/cache.py, as the
waiver route does for last-30 stats. Analysis lives in analysis/outlook.py.

Yahoo cost: season totals one call per 25 players not in the shared cache (refreshed
daily); last-season totals one call per 25 players the app has never seen (kept for
good: they never change); last season's game key two calls once per process.
"""

from __future__ import annotations

import logging

import pandas as pd
import requests

from data import cache
from data import demo as demo_module
from data import players as players_module

logger = logging.getLogger(__name__)

# NHL game key -> last season's game key. Never changes; one worker, so a dict will do.
_PREV_GAME_KEY: dict[str, str | None] = {}


def rows_by_key(df: pd.DataFrame | None) -> dict[str, dict]:
    """DataFrame of player rows -> {player_key: {column: value}}, NaNs dropped."""
    if df is None or df.empty or "player_key" not in df.columns:
        return {}
    out: dict[str, dict] = {}
    for rec in df.to_dict("records"):
        key = rec.pop("player_key")
        out[key] = {k: v for k, v in rec.items() if v is not None and not (isinstance(v, float) and v != v)}
    return out


def season_rows(df: pd.DataFrame | None) -> dict[str, dict]:
    """Season rows with games played (older cached pools have none: skip them)."""
    return {k: r for k, r in rows_by_key(df).items() if int(r.get("games_played") or 0) > 0}


def _cached(kind: str, scope: str, keys: list[str], fetch) -> dict[str, dict]:
    """Rows for `keys` from the shared cache, fetching only the missing ones.

    Players Yahoo returns nothing for (rookies, for last season) are stored with
    games_played 0, so they are not asked for again.
    """
    keys = list(dict.fromkeys(keys))
    cached = None if cache.is_player_stats_stale(kind, scope) else cache.read_player_stats_cache(kind, scope)
    have = set(cached["player_key"]) if cached is not None and not cached.empty else set()
    missing = [k for k in keys if k not in have]
    if missing:
        try:
            new = fetch(missing)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            logger.warning("%s stats unavailable", kind, exc_info=True)
            new = None
        if new is not None:
            got = set(new["player_key"]) if not new.empty else set()
            blanks = pd.DataFrame([{"player_key": k, "games_played": 0} for k in missing if k not in got])
            new = pd.concat([d for d in (new, blanks) if not d.empty], ignore_index=True)
            if not new.empty:
                cache.upsert_player_stats_cache(kind, scope, new)
                cached = new if cached is None else pd.concat(
                    [cached[~cached["player_key"].isin(new["player_key"])], new], ignore_index=True
                )
    if cached is None or cached.empty:
        return {}
    return rows_by_key(cached[cached["player_key"].isin(keys)])


def previous_game_key(session, league_key: str) -> str | None:
    """Last season's NHL game key for a league ('465.l.8977' -> '453'), memoised."""
    game_key = league_key.split(".")[0]
    if game_key not in _PREV_GAME_KEY:
        try:
            _PREV_GAME_KEY[game_key] = players_module.get_previous_game_key(session, game_key)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            logger.warning("previous game key unavailable for %s", game_key, exc_info=True)
            return None
    return _PREV_GAME_KEY[game_key]


def live_season_stats(session, player_keys: list[str], id_to_name: dict) -> dict[str, dict]:
    """Season-to-date totals + games_played for explicit keys (e.g. rosters)."""
    scope = cache.lastmonth_scope(id_to_name)
    rows = _cached("season", scope, player_keys,
                   lambda ks: players_module.fetch_season_batch(session, ks, id_to_name))
    return {k: r for k, r in rows.items() if int(r.get("games_played") or 0) > 0}


def live_prev_stats(session, league_key: str, player_keys: list[str], id_to_name: dict) -> dict[str, dict]:
    """Last season's totals + games_played, keyed by this season's player keys."""
    prev_key = previous_game_key(session, league_key)
    if not prev_key:
        return {}
    scope = f"{prev_key}_{cache.lastmonth_scope(id_to_name)}"
    return _cached("prevseason", scope, player_keys,
                   lambda ks: players_module.fetch_prev_season_batch(session, ks, id_to_name, prev_key))


def demo_season_stats() -> dict[str, dict]:
    """Demo counterpart of live_season_stats: the snapshot's season pool (with games
    played), plus the projection pair, whose "last 30" rows are really season to date."""
    out = season_rows(demo_module.load_season_pool())
    for key, row in demo_module.get_projection_pair_data()["lastmonth_stats"].items():
        out.setdefault(key, row)
    return out


def demo_prev_stats() -> dict[str, dict]:
    """Demo counterpart of live_prev_stats."""
    return rows_by_key(demo_module.load_prev_season_pool())
