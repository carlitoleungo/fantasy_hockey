import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pandas as pd
import requests
from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import RedirectResponse

from analysis.off_nights import off_night_games, off_nights, week_strip
from analysis.projection import is_rate_stat
from analysis.team_scores import stat_columns
from analysis.add_drop import drop_candidates, swap_preview
from analysis.win_chance import move_level
from analysis.waiver_ranking import (
    filter_by_position,
    project_rest_of_week,
    rank_players,
    shade_levels,
)
from auth.oauth import make_session
from data import cache
from data import demo as demo_module
from data.client import get_league_settings, get_stat_categories
from data.leagues import get_league_name
from data.matchups import get_cached_matchups, get_matchups
from data.players import fetch_lastmonth_batch, fetch_season_pool
from data.schedule import count_games, get_remaining_games, get_week_slates, to_nhl_abbr
from data.scoreboard import get_current_matchup
from db.connection import db_dep
from web.middleware.session import CurrentUser, require_user
from web.routes.common import STAT_FALLBACK_ABBREV as _STAT_FALLBACK_ABBREV
from web.routes.common import get_league_key, my_team_key, shell_context, team_name_for_key
from analysis.season import weak_categories
from analysis.team_scores import lower_is_better_from_categories
from analysis.outlook import outlook_lines, paced_for_roster, player_marks
from analysis.rising import rising_players
from analysis import player_groups
from web import outlook as outlook_data
from web.routes.projection import (
    _live_matchup_inputs,
    demo_matchup_inputs,
    projected_lastmonth,
    schedule_kwargs,
    week_projection,
)
from web.templates import templates

logger = logging.getLogger(__name__)

PAGE_SIZE = 25

SEASON = "Season"
LAST_30 = "Last 30 days"
REST_OF_WEEK = "Rest of week"
NEXT_WEEK = "Next week"
PERIODS = (SEASON, LAST_30, REST_OF_WEEK, NEXT_WEEK)
# Periods built from the last-30-day pool (the projections start from it).
_LASTMONTH_PERIODS = (LAST_30, REST_OF_WEEK, NEXT_WEEK)
# Periods that project projected pace over a week's games.
_PROJECTED_PERIODS = (REST_OF_WEEK, NEXT_WEEK)

# (league_key, weeks ahead) -> (cached_on, week_start, week_end), or None dates when the
# season has no such week. A week's dates change at most once a day, so keep them in
# memory instead of asking Yahoo's scoreboard on every filter change. Per copy of the
# app (CLAUDE.md rule 5): a cold start or another copy just asks again.
_week_dates_cache: dict[tuple[str, int], tuple[date, tuple[date, date] | None]] = {}


def _current_week_dates(session, league_key: str, ahead: int = 0) -> tuple[date, date] | None:
    """Return (week_start, week_end) of the current fantasy week (or `ahead` weeks
    later), cached for the day. None when the season ends before that week."""
    today = date.today()
    hit = _week_dates_cache.get((league_key, ahead))
    if hit and hit[0] == today:
        return hit[1]
    settings = get_league_settings(session, league_key)
    week = int(settings["current_week"]) + ahead
    dates = None
    if week <= int(settings.get("end_week") or week):
        matchup = get_current_matchup(session, league_key, week)
        dates = date.fromisoformat(matchup["week_start"]), date.fromisoformat(matchup["week_end"])
    _week_dates_cache[(league_key, ahead)] = (today, dates)
    return dates

router = APIRouter()
public_router = APIRouter()


@router.get("/waiver")
def waiver_shell(
    request: Request,
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)
    session = make_session(current_user.access_token)
    selected_league_name = get_league_name(session, league_key)
    # Only the stat column names are needed here, so prefer the cache.
    df = get_cached_matchups(league_key)
    if df is None or df.empty:
        df = get_matchups(session, league_key)
    stat_cols = stat_columns(df) if df is not None and not df.empty else []
    raw_cats = get_stat_categories(session, league_key)
    stat_abbrev = {
        **_STAT_FALLBACK_ABBREV,
        **{c["stat_name"]: c["abbreviation"] for c in raw_cats if c["is_enabled"]},
    }
    # Opens ranked on your weak categories (cached weekly totals; the team lookup is
    # memoised per session, so no new Yahoo call on a warm session).
    targets = weak_categories(df, team_name_for_key(df, my_team_key(current_user, league_key)), stat_cols,
                              lower_is_better_from_categories(raw_cats)) if stat_cols else []
    return templates.TemplateResponse(
        request,
        "waiver/index.html",
        {
            "stat_cols": stat_cols,
            "stat_abbrev": stat_abbrev,
            "default_stats": player_groups.suggestable(targets),
            **_group_context(raw_cats, stat_cols),
            "form_action": "/api/waiver/players",
            **shell_context(current_user, league_name=selected_league_name),
        },
    )


@public_router.get("/demo/waiver")
def demo_waiver_shell(request: Request):
    matchups_df = demo_module.get_matchups()
    stat_cols = stat_columns(matchups_df) if matchups_df is not None and not matchups_df.empty else []
    raw_cats = demo_module.get_stat_categories()
    stat_abbrev = {
        **_STAT_FALLBACK_ABBREV,
        **{c["stat_name"]: c["abbreviation"] for c in raw_cats if c["is_enabled"]},
    }
    targets = weak_categories(matchups_df, team_name_for_key(matchups_df, demo_module.get_my_team_key()),
                              stat_cols, lower_is_better_from_categories(raw_cats)) if stat_cols else []
    return templates.TemplateResponse(
        request,
        "waiver/index.html",
        {
            "stat_cols": stat_cols,
            "stat_abbrev": stat_abbrev,
            "default_stats": player_groups.suggestable(targets),
            **_group_context(raw_cats, stat_cols),
            "form_action": "/demo/api/waiver/players",
            **shell_context(None, demo=True, league_name="Demo League"),
        },
    )


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _group_context(categories: list[dict], stat_cols: list[str]) -> dict:
    """Template context for the Skaters/Goalies switch: which group each category
    chip belongs to, and which group the page opens on."""
    cat_groups = player_groups.category_groups(categories)
    group_stats = {code: [s for s in stat_cols if cat_groups.get(s, "P") == code]
                   for code, _label, _pos in player_groups.GROUPS}

    def default_group(pre_stats: list[str], asked: str | None) -> str:
        if asked in group_stats:
            return asked
        return player_groups.default_group(pre_stats, cat_groups)

    return {
        "groups": player_groups.GROUPS,
        "group_labels": {code: label for code, label, _pos in player_groups.GROUPS},
        "group_stats": group_stats,
        "cat_groups": cat_groups,
        "default_group": default_group,
    }


def _merge_pool(existing: pd.DataFrame, new_rows: pd.DataFrame) -> pd.DataFrame:
    """
    Union two DataFrames on player_key, keeping existing rows on conflict.

    New rows whose player_key is already present are discarded — the existing
    data is preferred so we don't overwrite season stats with a different sort's
    copy of the same player.
    """
    if new_rows.empty:
        return existing
    if existing.empty:
        return new_rows.copy()
    fresh = new_rows[~new_rows["player_key"].isin(existing["player_key"])]
    return pd.concat([existing, fresh], ignore_index=True)


# Move icons need this week's projection for both teams: about six Yahoo calls, so
# they're fetched only while the Moves switch is on and kept for 10 minutes
# (Carlin, 2026-12-04). In memory, per copy of the app (CLAUDE.md rule 5): a cold start or
# another copy refetches.
_MOVES_TTL_SECONDS = 600
# (league, team) -> (fetched at, matchup inputs or None, week projection or None)
_week_projection_cache: dict[tuple[str, str], tuple[float, dict | None, dict | None]] = {}


def _cached_week(session, league_key: str, team_key: str) -> tuple[dict | None, dict | None]:
    """This week's matchup inputs and projection for my team, cached 10 minutes.
    Shared by the move icons and the add/drop preview."""
    key = (league_key, team_key)
    hit = _week_projection_cache.get(key)
    if hit and time.time() - hit[0] < _MOVES_TTL_SECONDS:
        return hit[1], hit[2]
    try:
        inputs = _live_matchup_inputs(session, league_key, team_key)
        proj = week_projection(inputs)
    except (requests.RequestException, ValueError, KeyError):
        logger.warning("week projection unavailable for %s", league_key, exc_info=True)
        return None, None
    if not inputs.get("has_matchup", True):
        inputs = None
    _week_projection_cache[key] = (time.time(), inputs, proj)
    return inputs, proj


def _cached_week_projection(session, league_key: str, team_key: str) -> dict | None:
    return _cached_week(session, league_key, team_key)[1]


def _page_moves(page_df: pd.DataFrame, stats: list[str], proj: dict | None) -> dict:
    """{row index: {stat: level}} for each cell where adding the player moves that
    category up a level this week (analysis.win_chance.move_level)."""
    if proj is None:
        return {}
    out: dict = {}
    for idx, row in page_df.iterrows():
        cells = {}
        for stat in stats:
            if is_rate_stat(stat) or stat not in proj["mine"]:
                continue
            lv = move_level(
                proj["mine"][stat], proj["theirs"].get(stat, 0.0), row.get(stat),
                proj["swing"].get(stat), proj["days"], stat in proj["lower"],
            )
            if lv:
                cells[stat] = lv
        if cells:
            out[idx] = cells
    return out


def _pool_slices(session, league_key: str, fetch_positions: list[str], stats: list[str],
                 name_to_id: dict, id_to_name: dict, sort: str = "season") -> pd.DataFrame:
    """Top-25 available players per (position, ranked stat), from the day's cache or Yahoo.

    sort "season" ranks on season totals; "recent" on the last 30 days (Yahoo's
    sort_type=lastmonth; the rows still carry season totals).
    """
    extra = {"sort_type": "lastmonth"} if sort == "recent" else {}

    def pool_for(pos: str, stat: str) -> pd.DataFrame:
        if not cache.is_player_pool_stale(league_key, pos, stat, sort=sort):
            cached = cache.read_player_pool(league_key, pos, stat, sort=sort)
            if cached is not None:
                return cached
        fetched = fetch_season_pool(
            session, league_key, name_to_id[stat], id_to_name,
            position=None if pos == "All" else pos, **extra,
        )
        if not fetched.empty:
            cache.write_player_pool(league_key, pos, stat, fetched, sort=sort)
        return fetched

    # Each (position, stat) pool is its own cache entry and, when stale, its own
    # Yahoo call: run them side by side, then merge in the original order so the
    # same copy of a player wins as before.
    jobs = [(pos, stat) for pos in fetch_positions for stat in stats if stat in name_to_id]
    with ThreadPoolExecutor(max_workers=4) as workers:
        parts = list(workers.map(lambda job: pool_for(*job), jobs))
    pool = pd.DataFrame()
    for part in parts:
        pool = _merge_pool(pool, part)
    return pool


def _waiver_post_impl(
    positions: list[str],
    stats: list[str],
    period: str,
    page: int,
    request: Request,
    *,
    demo: bool = False,
    session=None,
    league_key: str | None = None,
    moves: bool = False,
    week_projection_fn: Callable[[], dict | None] | None = None,
    rising: bool = False,
    group: str | None = None,
):
    form_action = "/demo/api/waiver/players" if demo else "/api/waiver/players"

    # Skaters or goalies, never both: rank only the chosen group's categories and
    # players (the form keeps the other group's picks for when you switch back).
    group = player_groups.normalise_group(group)
    cats = []
    if stats:
        cats = demo_module.get_stat_categories() if demo else get_stat_categories(session, league_key)
        cat_groups = player_groups.category_groups(cats)
        stats = [s for s in stats if cat_groups.get(s, player_groups.DEFAULT_GROUP) == group]
    group_positions = next(pos for code, _label, pos in player_groups.GROUPS if code == group)
    # Rising reads the skater outlook (spec 050); goalies have none.
    rising = rising and group == "P"

    # Empty list or an "All" selection means "no position filter" — fetch and
    # show the combined "All" pool. Otherwise fetch/filter each selected position.
    selected = [p for p in positions if p and p != "All" and p in group_positions]

    # Empty-state: no stats selected (for this group)
    if not stats:
        return templates.TemplateResponse(
            request,
            "waiver/_table.html",
            {
                "rows": None,
                "stats": [],
                "period": period,
                "total_rows": 0,
                "total_pages": 1,
                "current_page": 0,
                "form_action": form_action,
            },
        )

    if demo:
        season_pool = demo_module.load_season_pool()
    else:
        name_to_id = {c["stat_name"]: c["stat_id"] for c in cats if c["is_enabled"]}
        id_to_name = {c["stat_id"]: c["stat_name"] for c in cats if c["is_enabled"]}

        # Fetch each selected position's pool separately (per-position cache
        # keys). fetch_season_pool returns only the top-25 per stat sort, so a
        # single "All" fetch would crowd out sparse positions (D, G). Empty
        # selection ⇒ fetch the combined "All" pool as before.
        fetch_positions = selected if selected else ["All"]

        season_pool = _pool_slices(session, league_key, fetch_positions, stats, name_to_id, id_to_name)
        if rising:
            # Risers often aren't top 25 on the season yet, so add the top 25 by the last
            # 30 days for each ranked stat (one call per slice, cached for the day).
            season_pool = _merge_pool(season_pool, _pool_slices(
                session, league_key, fetch_positions, stats, name_to_id, id_to_name, sort="recent"))

    # Only the chosen group, and only players on an active roster (not NA / IR-NR),
    # before any last-30 fetch so hidden players cost no Yahoo calls.
    season_pool = player_groups.active_only(player_groups.in_group(season_pool, group))

    # ---------------------------------------------------------------------------
    # Last 30 days branch
    # ---------------------------------------------------------------------------
    games_remaining_map: dict = {}

    if period not in PERIODS:
        period = SEASON
    has_lastmonth = False

    lm_pool = pd.DataFrame()
    if period in _LASTMONTH_PERIODS or rising:
        if demo:
            lm_pool = demo_module.load_lastmonth_pool()
        else:
            pool_keys = set(season_pool["player_key"]) if not season_pool.empty else set()

            # Read from cache if fresh; otherwise start with empty
            lm_pool = pd.DataFrame()
            # Shared across leagues that score the same categories.
            lm_scope = cache.lastmonth_scope(id_to_name)
            if not cache.is_lastmonth_stale(lm_scope):
                cached_lm = cache.read_lastmonth_cache(lm_scope)
                if cached_lm is not None and not cached_lm.empty:
                    lm_pool = cached_lm[cached_lm["player_key"].isin(pool_keys)].copy()

            # Fetch stats for any keys missing from the cache
            cached_keys = set(lm_pool["player_key"]) if not lm_pool.empty else set()
            missing_keys = pool_keys - cached_keys
            if missing_keys:
                new_lm = fetch_lastmonth_batch(session, list(missing_keys), id_to_name)
                if not new_lm.empty:
                    cache.upsert_lastmonth_cache(lm_scope, new_lm)
                    lm_pool = _merge_pool(lm_pool, new_lm)

    if period not in _LASTMONTH_PERIODS:
        base_df = season_pool
    elif lm_pool.empty:
        # Fallback: use season stats
        base_df = season_pool
    else:
        # Last-month rows carry stats only; names, team, positions and status
        # come from the season pool (live and demo alike).
        meta_cols = ["player_key", "player_name", "team_abbr", "display_position", "status"]
        season_meta = season_pool[[c for c in meta_cols if c in season_pool.columns]]
        lm_stats = lm_pool.drop(columns=[c for c in season_meta.columns if c != "player_key" and c in lm_pool.columns])
        base_df = season_meta.merge(lm_stats, on="player_key", how="inner")
        has_lastmonth = True

    # Games remaining this week, and how many land on off-nights, shown in every
    # period. One NHL schedule fetch gives both. If Yahoo's scoreboard or the NHL
    # schedule fails or returns something unexpected, fall back to empty maps
    # (em dashes in GR and OFF) rather than failing the whole table.
    team_abbrs = base_df["team_abbr"].unique().tolist() if "team_abbr" in base_df.columns else []
    next_week = period == NEXT_WEEK
    slates = None
    week = None
    no_next_week = False
    if demo:
        if next_week:
            # The snapshot has no next week: the demo week's schedule a week later
            # (same as the add/drop preview's Next week).
            full, start, end = demo_module.load_next_week_slate()
            slates, week = {"full": full, "remaining": full}, (start, end)
        else:
            slates, week = demo_module.load_week_slates(), demo_module.DEMO_WEEK
    else:
        try:
            week = _current_week_dates(session, league_key, ahead=1 if next_week else 0)
            no_next_week = next_week and week is None
            if week and team_abbrs:
                slates = get_week_slates(week[0], week[1])
        except (requests.RequestException, ValueError, KeyError):
            logger.warning("games remaining unavailable for %s", league_key, exc_info=True)
            slates = None
    off_night_map: dict = {}
    strips: dict = {}
    if slates is not None and team_abbrs:
        games_remaining_map = count_games(team_abbrs, slates["remaining"])
        nights = off_nights(slates["full"], week[0], week[1])
        off_night_map = {
            abbr: off_night_games(to_nhl_abbr(abbr), slates["remaining"], nights)
            for abbr in team_abbrs
        }
        # Week strip per NHL team: same slate, no extra calls.
        today = demo_module.DEMO_TODAY if demo else date.today()
        strips = {
            abbr: week_strip(to_nhl_abbr(abbr), slates["full"], nights, week[0], week[1], today)
            for abbr in team_abbrs
        }

    # Projected pace and running hot/cold marks (spec 050): season totals come with
    # the pool; last season is one call per 25 players never seen, then kept for good.
    pool_players = base_df[["player_key", "display_position"]].to_dict("records") if not base_df.empty else []
    season_stats = outlook_data.season_rows(season_pool)
    if not demo and not season_stats and pool_players:
        # Yahoo's league player list leaves games played out of its stats, so the pool
        # can't give per-game pace. Season totals with games played come from the shared
        # season cache instead (one call per 25 players, refreshed daily for everyone).
        pool_skaters = [p["player_key"] for p in pool_players if "G" not in str(p["display_position"]).split(",")]
        season_stats = outlook_data.live_season_stats(session, pool_skaters, id_to_name)
    skater_keys = [p["player_key"] for p in pool_players
                   if p["player_key"] in season_stats and "G" not in str(p["display_position"]).split(",")]
    if demo:
        prev_stats = outlook_data.demo_prev_stats()
    elif skater_keys:
        prev_stats = outlook_data.live_prev_stats(session, league_key, skater_keys, id_to_name)
    else:
        prev_stats = {}
    lm_rows = outlook_data.rows_by_key(lm_pool) if has_lastmonth else {}
    marks = player_marks(pool_players, season_stats, lm_rows, prev_stats, cats,
                         [s for s in stats if s in base_df.columns])

    # Rising: producing more over the last 30 days, and the outlook backs it.
    if rising and not base_df.empty:
        risers = rising_players(pool_players, season_stats, outlook_data.rows_by_key(lm_pool),
                                prev_stats, cats, stats)
        base_df = base_df[base_df["player_key"].isin(risers)].reset_index(drop=True)

    # Rest of week: projected per-game pace x games left. Without last-30 data or games
    # remaining there is nothing to project from, so show last-30 (or season) values
    # and say so.
    projection_unavailable = False
    if period in _PROJECTED_PERIODS:
        if has_lastmonth and games_remaining_map:
            base_df = _with_pace(base_df, paced_for_roster(lm_rows, pool_players, season_stats, prev_stats, cats))
            base_df = project_rest_of_week(base_df, [s for s in stats if s in base_df.columns], games_remaining_map)
        else:
            projection_unavailable = True

    # Union the pool across each selected position, de-duplicated on player_key.
    # "All"/empty ⇒ no position filter.
    if not selected or base_df.empty:
        filtered_df = base_df
    else:
        filtered_df = (
            pd.concat(
                [filter_by_position(base_df, p) for p in selected],
                ignore_index=True,
            )
            .drop_duplicates(subset="player_key")
            .reset_index(drop=True)
        )

    # Guard rank_players against missing columns
    safe_cats = [s for s in stats if s in filtered_df.columns]
    if safe_cats and not filtered_df.empty:
        ranked_df = rank_players(filtered_df, safe_cats)
    else:
        ranked_df = filtered_df.copy()
        if "composite_rank" not in ranked_df.columns:
            ranked_df["composite_rank"] = None

    if games_remaining_map and "team_abbr" in ranked_df.columns and "games_remaining" not in ranked_df.columns:
        # A team missing from the map is unknown (em dash), not 0.
        ranked_df["games_remaining"] = ranked_df["team_abbr"].map(games_remaining_map)
    if off_night_map and "team_abbr" in ranked_df.columns:
        ranked_df["off_night_games"] = ranked_df["team_abbr"].map(off_night_map)

    shades = shade_levels(ranked_df, safe_cats) if safe_cats and not ranked_df.empty else None

    total_rows = len(ranked_df)
    total_pages = max(1, (total_rows + PAGE_SIZE - 1) // PAGE_SIZE)

    # Clamp page to valid range
    page = max(0, min(page, total_pages - 1))

    page_df = ranked_df.iloc[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
    page_shades = (
        shades.iloc[page * PAGE_SIZE : (page + 1) * PAGE_SIZE].to_dict("index")
        if shades is not None
        else {}
    )
    # Move icons: only for Rest of week, where each cell is the player's line for
    # this week, so it can be added to my projected total.
    moves_need_rest_of_week = moves and period != REST_OF_WEEK
    page_moves = {}
    if moves and period == REST_OF_WEEK and not projection_unavailable and week_projection_fn:
        page_moves = _page_moves(page_df, safe_cats, week_projection_fn())

    stat_abbrev = {
        **_STAT_FALLBACK_ABBREV,
        **{c["stat_name"]: c["abbreviation"] for c in cats if c.get("is_enabled") and c.get("abbreviation")},
    }

    return templates.TemplateResponse(
        request,
        "waiver/_table.html",
        {
            "rows": page_df,
            "stats": safe_cats,
            "period": period,
            "total_rows": total_rows,
            "total_pages": total_pages,
            "current_page": page,
            "page_size": PAGE_SIZE,
            "form_action": form_action,
            "is_rate_stat": is_rate_stat,
            "shades": page_shades,
            "stat_abbrev": stat_abbrev,
            "projection_unavailable": projection_unavailable,
            "no_next_week": no_next_week,
            "moves_on": moves,
            "rising_on": rising,
            "moves_need_rest_of_week": moves_need_rest_of_week,
            "moves": page_moves,
            "strips": strips,
            "marks": {k: marks[k] for k in page_df["player_key"] if k in marks} if not page_df.empty else {},
            "preview_url": "/demo/api/waiver/preview" if demo else "/api/waiver/preview",
        },
    )


# ---------------------------------------------------------------------------
# POST handlers
# ---------------------------------------------------------------------------

@router.post("/api/waiver/players")
def waiver_players(
    request: Request,
    positions: list[str] = Form([]),
    stats: list[str] = Form([]),
    period: str = Form("Season"),
    page: int = Form(0),
    moves: str = Form(""),
    rising: str = Form(""),
    group: str = Form(player_groups.DEFAULT_GROUP),
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)
    session = make_session(current_user.access_token)

    def week_projection_fn():
        team_key = my_team_key(current_user, league_key)
        return _cached_week_projection(session, league_key, team_key) if team_key else None

    return _waiver_post_impl(
        positions, stats, period, page, request,
        demo=False, session=session, league_key=league_key,
        moves=bool(moves), week_projection_fn=week_projection_fn, rising=bool(rising),
        group=group,
    )


@public_router.post("/demo/api/waiver/players")
def demo_waiver_players(
    request: Request,
    positions: list[str] = Form([]),
    stats: list[str] = Form([]),
    period: str = Form("Season"),
    page: int = Form(0),
    moves: str = Form(""),
    rising: str = Form(""),
    group: str = Form(player_groups.DEFAULT_GROUP),
):
    return _waiver_post_impl(
        positions, stats, period, page, request,
        demo=True, moves=bool(moves), rising=bool(rising), group=group,
        week_projection_fn=lambda: week_projection(demo_matchup_inputs()),
    )


# ---------------------------------------------------------------------------
# Add/drop preview (round 6, Carlin 2026-12-04): tap a player, pick a drop, see this
# week's totals and win chances before and after. Uses the same cached week inputs
# as the move icons.
# ---------------------------------------------------------------------------

def _with_pace(df: pd.DataFrame, paced: dict[str, dict]) -> pd.DataFrame:
    """Last-30 pool rows with their stat totals replaced by the paced rows (same
    games_played), so per game = total / games_played gives projected pace."""
    df = df.copy()
    for col in df.columns:
        if col in ("player_key", "games_played") or not pd.api.types.is_numeric_dtype(df[col]):
            continue
        df[col] = [paced.get(k, {}).get(col, v) for k, v in zip(df["player_key"], df[col])]
    return df


def _lastmonth_row(row: dict) -> dict:
    """A last-30 pool row as project_team_stats wants it: stat -> value, NaN dropped."""
    return {k: v for k, v in row.items() if k != "player_key" and v is not None and v == v}


def _preview_impl(
    request: Request,
    *,
    inputs: dict | None,
    proj: dict | None,
    add: dict,
    add_lastmonth: dict | None,
    add_games: int | None,
    drop: str | None,
    preview_url: str,
    yahoo_url: str | None,
    add_season: dict | None = None,
    add_prev: dict | None = None,
    h: str = "tw",
    nxt_fn=None,
):
    """`h` picks the week judged: "tw" the rest of this week, "nw" next week
    (`nxt_fn` returns the move planner's next-week bundle, or None at season end)."""
    h = "nw" if h == "nw" and nxt_fn is not None else "tw"
    ctx = {"add": add, "preview_url": preview_url, "yahoo_url": yahoo_url, "available": False, "h": h}
    if inputs is None or proj is None or not add_lastmonth or add_games is None:
        return templates.TemplateResponse(request, "waiver/_preview.html", ctx)
    nxt = nxt_fn() if h == "nw" else None
    if h == "nw" and nxt is None:
        h = ctx["h"] = "tw"
        ctx["no_next_week"] = True
    # Projected pace for the roster and the added player (spec 050).
    key = add["player_key"]
    cats = inputs["stat_categories"]
    outlook = outlook_lines(add, add_season, add_lastmonth, add_prev, cats)
    add_lastmonth = paced_for_roster(
        {key: add_lastmonth}, [add], {key: add_season} if add_season else None,
        {key: add_prev} if add_prev else None, cats,
    )[key]
    if h == "nw":
        # Next week: the move planner's week (next opponent, next week's schedule,
        # nothing banked), with the add's games that week. No extra Yahoo calls.
        from web.routes.moves import next_week  # moves imports this module

        week = next_week(inputs, proj, nxt)
        add_games = count_games([add["team_abbr"]], nxt["slate"]).get(add["team_abbr"], 0)
        kwargs = dict(
            my_current=week["current"],
            theirs=week["theirs"],
            lastmonth_stats=week["lastmonth_stats"],
            games_remaining={**week["games"], add["team_abbr"]: add_games},
            stat_categories=week["stat_categories"],
            swing=week["swing"],
            days=week["days"],
            lower=week["lower"],
            add=add,
            add_lastmonth=add_lastmonth,
            theirs_sims=week["theirs_sims"],
            team_games_lastmonth=week["team_games_lastmonth"],
            games_played_week=week["games_played_week"],
            lineup=week["lineup"],
        )
        start, end = date.fromisoformat(nxt["week_start"]), date.fromisoformat(nxt["week_end"])
        opponent = nxt.get("opponent_name") or ""
    else:
        kwargs = dict(
            my_current=inputs["my_current"],
            theirs=proj["theirs"],
            lastmonth_stats=projected_lastmonth(inputs),
            games_remaining={**inputs["games_remaining"], add["team_abbr"]: add_games},
            stat_categories=inputs["stat_categories"],
            swing=proj["swing"],
            days=proj["days"],
            lower=proj["lower"],
            add=add,
            add_lastmonth=add_lastmonth,
            theirs_sims=proj.get("theirs_sims"),
            **schedule_kwargs(inputs),
        )
        start, end = date.fromisoformat(inputs["week_start"]), date.fromisoformat(inputs["week_end"])
        opponent = inputs.get("opponent_name", "")
    roster = [p for p in inputs["my_roster"] if p["player_key"] != add["player_key"]]
    candidates = drop_candidates(roster, **kwargs)
    keys = [c["player_key"] for c in candidates]
    if not candidates:
        return templates.TemplateResponse(request, "waiver/_preview.html", ctx)
    drop_key = drop if drop in keys else keys[0]
    result = swap_preview(my_roster=roster, drop_key=drop_key, **kwargs)
    abbrev = {**_STAT_FALLBACK_ABBREV,
              **{c["stat_name"]: c["abbreviation"] for c in inputs["stat_categories"] if c.get("abbreviation")}}
    ctx.update(
        available=True,
        candidates=candidates,
        drop_key=drop_key,
        result=result,
        add_games=add_games,
        opponent_name=opponent,
        week_range=f"{start:%b} {start.day} – {end:%b} {end.day}",
        stat_abbrev=abbrev,
        is_rate_stat=is_rate_stat,
        outlook=outlook,
    )
    return templates.TemplateResponse(request, "waiver/_preview.html", ctx)


def _add_from_query(player_key: str, name: str, team: str, pos: str, status: str) -> dict:
    return {"player_key": player_key, "player_name": name, "team_abbr": team,
            "display_position": pos, "status": status, "roster_slot": "BN"}


@router.get("/api/waiver/preview")
def waiver_preview(
    request: Request,
    player_key: str = Query(...),
    name: str = Query(""),
    team: str = Query(""),
    pos: str = Query(""),
    status: str = Query(""),
    drop: str | None = Query(None),
    h: str = Query("tw"),
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)
    session = make_session(current_user.access_token)
    add = _add_from_query(player_key, name, team, pos, status)
    team_key = my_team_key(current_user, league_key)
    inputs, proj = _cached_week(session, league_key, team_key) if team_key else (None, None)
    add_lm = None
    add_games = None
    add_season = add_prev = None
    if inputs is not None:
        id_to_name = {c["stat_id"]: c["stat_name"] for c in inputs["stat_categories"] if c["is_enabled"]}
        scope = cache.lastmonth_scope(id_to_name)
        cached = cache.read_lastmonth_cache(scope)
        if cached is not None and not cached.empty and player_key in set(cached["player_key"]):
            add_lm = _lastmonth_row(cached[cached["player_key"] == player_key].iloc[0].to_dict())
        else:
            # Not in the shared last-30 cache yet: one call for this player, then cached.
            try:
                fetched = fetch_lastmonth_batch(session, [player_key], id_to_name)
            except (requests.RequestException, ValueError, KeyError):
                logger.warning("last-30 stats unavailable for %s", player_key, exc_info=True)
                fetched = pd.DataFrame()
            if not fetched.empty:
                cache.upsert_lastmonth_cache(scope, fetched)
                add_lm = _lastmonth_row(fetched.iloc[0].to_dict())
        add_season = outlook_data.live_season_stats(session, [player_key], id_to_name).get(player_key)
        add_prev = outlook_data.live_prev_stats(session, league_key, [player_key], id_to_name).get(player_key)
        add_games = inputs["games_remaining"].get(team)
        if add_games is None and team:
            try:
                week_end = date.fromisoformat(inputs["week_end"])
                from_date = max(date.today(), date.fromisoformat(inputs["week_start"]))
                add_games = get_remaining_games([team], from_date, week_end).get(team, 0)
            except (requests.RequestException, ValueError, KeyError):
                add_games = None
    def nxt_fn():
        from web.routes.moves import _live_next  # moves imports this module

        try:
            return _live_next(session, league_key, team_key, inputs)
        except (requests.RequestException, ValueError, KeyError):
            logger.warning("next week unavailable for %s", league_key, exc_info=True)
            return None

    league_id = league_key.split(".l.")[-1]
    return _preview_impl(
        request, inputs=inputs, proj=proj, add=add, add_lastmonth=add_lm, add_games=add_games,
        drop=drop, preview_url="/api/waiver/preview",
        yahoo_url=f"https://hockey.fantasysports.yahoo.com/hockey/{league_id}",
        add_season=add_season, add_prev=add_prev, h=h, nxt_fn=nxt_fn,
    )


@public_router.get("/demo/api/waiver/preview")
def demo_waiver_preview(
    request: Request,
    player_key: str = Query(...),
    name: str = Query(""),
    team: str = Query(""),
    pos: str = Query(""),
    status: str = Query(""),
    drop: str | None = Query(None),
    h: str = Query("tw"),
):
    from web.routes.moves import _demo_next  # moves imports this module

    inputs = demo_matchup_inputs()
    proj = week_projection(inputs)
    lm = demo_module.load_lastmonth_pool()
    hit = lm[lm["player_key"] == player_key]
    add_lm = _lastmonth_row(hit.iloc[0].to_dict()) if not hit.empty else None
    add_games = inputs["games_remaining"].get(team)
    if add_games is None and team:
        add_games = count_games([team], demo_module.load_week_slates()["remaining"]).get(team, 0)
    return _preview_impl(
        request, inputs=inputs, proj=proj, add=_add_from_query(player_key, name, team, pos, status),
        add_lastmonth=add_lm, add_games=add_games, drop=drop,
        preview_url="/demo/api/waiver/preview", yahoo_url=None,
        add_season=outlook_data.demo_season_stats().get(player_key),
        add_prev=outlook_data.demo_prev_stats().get(player_key),
        h=h, nxt_fn=lambda: _demo_next(inputs),
    )

