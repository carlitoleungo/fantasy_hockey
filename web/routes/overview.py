import pandas as pd
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from analysis.matchup_sim import simulate, tally
from analysis.projection import is_rate_stat
from analysis.season import (
    all_play,
    all_play_position,
    completed_weeks,
    percentiles,
    season_table,
)
from analysis.team_scores import (
    LOWER_IS_BETTER,
    rank_shade_levels,
    stat_columns,
    weekly_scores_ranked,
)
from auth.oauth import make_session
from data import demo as demo_module
from data.leagues import get_league_name
from data.matchups import get_cached_matchups, get_matchups
from db.connection import db_dep
from web.middleware.session import CurrentUser, require_user
from web.routes.common import (
    STAT_FALLBACK_ABBREV,
    get_league_key,
    my_team_key,
    shell_context,
    team_name_for_key,
)
from web.routes.season import my_season_context
from web.templates import templates

router = APIRouter()
public_router = APIRouter()

_DEMO_PREFIX = "/demo"


# ---------------------------------------------------------------------------
# Shared compute + render (live and demo routes both call these)
# ---------------------------------------------------------------------------

def _has_data(df: pd.DataFrame | None) -> bool:
    return df is not None and not df.empty


def _format_helpers() -> dict:
    """Template helpers shared by the Leaderboard and Head-to-Head tables."""
    return {
        "stat_abbrev": STAT_FALLBACK_ABBREV,
        "is_rate_stat": is_rate_stat,
        "lower_is_better": LOWER_IS_BETTER,
    }


def _week_table_context(df: pd.DataFrame, week: int, my_team: str | None) -> dict:
    """The ranked-table keys shared by the full page and the week fragment."""
    ranked = weekly_scores_ranked(df, week)
    cols = stat_columns(df)
    if ranked.empty or not ranked[cols].fillna(0).ne(0).any().any():
        # No games played yet (every stat zero or missing): a table of zeros
        # ranks nobody, so show the empty state instead.
        return {
            "ranked": None, "shades": {}, "stat_cols": cols, "team_count": len(ranked),
            "week": week, "my_team": my_team, "no_games": True, **_format_helpers(),
        }
    shades = rank_shade_levels(ranked[cols])
    return {
        "ranked": ranked,
        "shades": shades.to_dict("index"),
        "stat_cols": cols,
        "team_count": len(ranked),
        "week": week,
        "my_team": my_team,
        "you": _week_you(df, ranked, week, my_team, cols),
        **_format_helpers(),
    }


def _week_you(df: pd.DataFrame, ranked: pd.DataFrame, week: int, my_team: str | None, cols: list[str]) -> dict | None:
    """The You card for one week: percentiles on that week's totals and that week's
    all-play record (against every other team that week)."""
    if not my_team or my_team not in set(ranked["team_name"]):
        return None
    mine = ranked[ranked["team_name"] == my_team].iloc[0]
    ap = all_play(df, [week])
    ap_me = ap[ap["team_name"] == my_team].iloc[0]
    # Week position by that week's avg category rank, as the table shows it.
    position = int((ranked["avg_rank"] < mine["avg_rank"]).sum()) + 1
    games = ap["w"] + ap["l"] + ap["t"]
    pct = (ap["w"] + 0.5 * ap["t"]) / games.where(games > 0, 1)
    my_pct = float(pct[ap["team_name"] == my_team].iloc[0])
    return {
        "team": my_team,
        "position": position,
        "pct": percentiles(ranked, my_team, cols),
        "vals": {c: mine[c] for c in cols},
        "ap_w": int(ap_me["w"]), "ap_l": int(ap_me["l"]), "ap_t": int(ap_me["t"]),
        "ap_position_label": _ordinal(int((pct > my_pct).sum()) + 1),
        "weeks": [{"week": int(week), "w": int(ap_me["w"]), "l": int(ap_me["l"]), "t": int(ap_me["t"])}],
        "single_week": True,
    }


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _season_context(df: pd.DataFrame, my_team: str | None) -> dict:
    """Season leaderboard and the You card, from completed weeks only."""
    weeks = completed_weeks(df)
    cols = stat_columns(df)
    season = season_table(df, weeks)
    you = None
    if my_team and my_team in set(season["team_name"]):
        mine = season[season["team_name"] == my_team].iloc[0]
        weekly = all_play(df, weeks)
        weekly = weekly[weekly["team_name"] == my_team].sort_values("week")
        you = {
            "team": my_team,
            "position": int(mine["position"]),
            "pct": percentiles(season, my_team, cols),
            "vals": {c: mine[c] for c in cols},
            "ap_w": int(mine["ap_w"]), "ap_l": int(mine["ap_l"]), "ap_t": int(mine["ap_t"]),
            "ap_position_label": _ordinal(all_play_position(season, my_team)),
            "weeks": weekly[["week", "w", "l", "t"]].to_dict("records"),
        }
    return {
        "season": season,
        "shades": rank_shade_levels(season[cols]).to_dict("index"),
        "stat_cols": cols,
        "first_week": weeks[0],
        "last_week": weeks[-1],
        "you": you,
        "my_team": my_team,
        **_format_helpers(),
    }


def _render_overview(
    request: Request,
    df: pd.DataFrame | None,
    *,
    prefix: str,
    shell: dict,
    my_team: str | None,
    view: str = "season",
):
    """Leaderboard page. `view` is "season" (default: You card + season table) or "week"."""
    view = "week" if view == "week" else "season"
    context = {
        "table_url": f"{prefix}/overview/table",
        "compare_url": f"{prefix}/overview/compare",
        "season_url": f"{prefix}/overview",
        "week_url": f"{prefix}/overview?view=week",
        "view": view,
        **shell,
    }
    if not _has_data(df):
        context.update({"weeks": [], "selected_week": None, "ranked": None, "stat_cols": [], "you": None})
    else:
        weeks = sorted(df["week"].unique().tolist())
        context.update({"weeks": weeks, "selected_week": weeks[-1]})
        if view == "season":
            context.update(_season_context(df, my_team))
            context["ms"] = my_season_context(df, my_team)
        else:
            context.update(_week_table_context(df, weeks[-1], my_team))
    return templates.TemplateResponse(request, "overview/index.html", context)


def _render_overview_table(
    request: Request, df: pd.DataFrame | None, week: int, my_team: str | None, prefix: str = ""
):
    if not _has_data(df):
        context = {"ranked": None, "shades": {}, "stat_cols": [], "team_count": 0, "week": week}
    else:
        context = _week_table_context(df, week, my_team)
    context["compare_url"] = f"{prefix}/overview/compare"
    return templates.TemplateResponse(request, "overview/_table.html", context)


def _compare_ranges(df: pd.DataFrame) -> dict[str, tuple[int, int]]:
    """Quick week ranges for the compare sheet: completed weeks, the last four of them,
    and the latest week (this week so far)."""
    weeks = sorted(int(w) for w in df["week"].unique())
    done = completed_weeks(df) or weeks
    return {
        "season": (int(done[0]), int(done[-1])),
        "last4": (int(done[max(len(done) - 4, 0)]), int(done[-1])),
        "week": (weeks[-1], weeks[-1]),
    }


def _render_compare(
    request: Request,
    df: pd.DataFrame | None,
    *,
    prefix: str,
    my_team: str | None,
    team_a: str | None = None,
    team_b: str | None = None,
    range_key: str | None = None,
    from_week: int | None = None,
    to_week: int | None = None,
):
    """Compare sheet: two teams' weekly averages over a week range, opened from a
    leaderboard row (replaces the Head-to-Head page, 2026-12-05)."""
    context = {"compare_url": f"{prefix}/overview/compare", **_format_helpers()}
    teams = sorted(df["team_name"].unique().tolist()) if _has_data(df) else []
    if len(teams) < 2:
        context.update({"sim": None})
        return templates.TemplateResponse(request, "overview/_compare.html", context)
    weeks = sorted(int(w) for w in df["week"].unique())
    ranges = _compare_ranges(df)
    team_a = team_a if team_a in teams else (my_team if my_team in teams else teams[0])
    team_b = team_b if team_b in teams and team_b != team_a else next(t for t in teams if t != team_a)
    if range_key in ranges:
        from_week, to_week = ranges[range_key]
    else:
        lo, hi = ranges["season"]
        from_week = from_week if from_week in weeks else lo
        to_week = to_week if to_week in weeks else hi
        if from_week > to_week:
            from_week, to_week = to_week, from_week
        range_key = next((k for k, v in ranges.items() if v == (from_week, to_week)), "custom")
    sim = simulate(df, team_a, team_b, from_week, to_week)
    context.update({
        "teams": teams, "weeks": weeks, "team_a": team_a, "team_b": team_b,
        "from_week": from_week, "to_week": to_week, "range_key": range_key,
        "sim": sim, "tally": tally(sim, team_a, team_b), "my_team": my_team,
    })
    return templates.TemplateResponse(request, "overview/_compare.html", context)


def _fragment_matchups(current_user: CurrentUser, league_key: str) -> pd.DataFrame | None:
    """Matchups for a fragment swap (week or team change) after a page load.

    The page load just refreshed the cache through get_matchups(), so read it
    without calling Yahoo; fall back to a fetch only when the cache is empty.
    """
    df = get_cached_matchups(league_key)
    if _has_data(df):
        return df
    return get_matchups(make_session(current_user.access_token), league_key)


def _demo_shell() -> dict:
    return shell_context(None, demo=True, league_name="Demo League")


def _demo_matchups() -> pd.DataFrame:
    return demo_module.get_matchups()


def _demo_my_team(df: pd.DataFrame | None) -> str | None:
    return team_name_for_key(df, demo_module.get_my_team_key())


def _my_team(current_user: CurrentUser, league_key: str, df: pd.DataFrame | None) -> str | None:
    return team_name_for_key(df, my_team_key(current_user, league_key))


# ---------------------------------------------------------------------------
# Live routes
# ---------------------------------------------------------------------------

@router.get("/overview")
def overview(
    request: Request,
    view: str = "season",
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)

    session = make_session(current_user.access_token)
    shell = shell_context(current_user, league_name=get_league_name(session, league_key))
    df = get_matchups(session, league_key)
    return _render_overview(
        request, df, prefix="", shell=shell, my_team=_my_team(current_user, league_key, df),
        view=view,
    )


@router.get("/overview/table")
def overview_table(
    week: int,
    request: Request,
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)

    df = _fragment_matchups(current_user, league_key)
    return _render_overview_table(request, df, week, _my_team(current_user, league_key, df))


@router.get("/overview/head-to-head")
def head_to_head(current_user: CurrentUser = Depends(require_user)):
    """The Head-to-Head page became the compare sheet on the Overview."""
    return RedirectResponse("/overview", status_code=302)


@router.get("/overview/compare")
def compare(
    request: Request,
    team_a: str | None = None,
    team_b: str | None = None,
    range: str | None = None,
    from_week: int | None = None,
    to_week: int | None = None,
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)

    df = _fragment_matchups(current_user, league_key)
    return _render_compare(
        request, df, prefix="", my_team=_my_team(current_user, league_key, df),
        team_a=team_a, team_b=team_b, range_key=range, from_week=from_week, to_week=to_week,
    )


# ---------------------------------------------------------------------------
# Demo routes (no auth required)
# ---------------------------------------------------------------------------

@public_router.get("/demo/overview")
def demo_overview(request: Request, view: str = "season"):
    df = _demo_matchups()
    return _render_overview(
        request, df, prefix=_DEMO_PREFIX, shell=_demo_shell(), my_team=_demo_my_team(df),
        view=view,
    )


@public_router.get("/demo/overview/table")
def demo_overview_table(week: int, request: Request):
    df = _demo_matchups()
    return _render_overview_table(request, df, week, _demo_my_team(df), prefix=_DEMO_PREFIX)


@public_router.get("/demo/overview/head-to-head")
def demo_head_to_head():
    return RedirectResponse(f"{_DEMO_PREFIX}/overview", status_code=302)


@public_router.get("/demo/overview/compare")
def demo_compare(
    request: Request,
    team_a: str | None = None,
    team_b: str | None = None,
    range: str | None = None,
    from_week: int | None = None,
    to_week: int | None = None,
):
    df = _demo_matchups()
    return _render_compare(
        request, df, prefix=_DEMO_PREFIX, my_team=_demo_my_team(df),
        team_a=team_a, team_b=team_b, range_key=range, from_week=from_week, to_week=to_week,
    )
