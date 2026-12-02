from functools import lru_cache

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from analysis.waiver_ranking import rank_players, shade_levels
from auth.oauth import make_session
from data import demo as demo_module
from data.leagues import get_user_hockey_leagues
from db.connection import db_dep
from web.middleware.session import CurrentUser, optional_user, require_user
from web.routes.common import get_league_key, shell_context
from web.templates import templates

router = APIRouter()

# The landing page shows a slice of the demo Waiver Wire so visitors see the product
# before handing over their Yahoo account. Demo data is a static snapshot: no Yahoo calls.
PREVIEW_STATS = ("Goals", "Assists", "Powerplay Points")
PREVIEW_ABBREV = {"Goals": "G", "Assists": "A", "Powerplay Points": "PPP"}
PREVIEW_ROWS = 5


@lru_cache(maxsize=1)
def landing_preview() -> dict:
    """Top demo waiver pickups over the last 30 days, ranked and shaded on PREVIEW_STATS."""
    season = demo_module.load_season_pool()
    last30 = demo_module.load_lastmonth_pool()
    meta = season[["player_key", "player_name", "team_abbr", "display_position", "status"]]
    pool = meta.merge(last30, on="player_key", how="inner")
    pool = pool[pool["display_position"] != "G"]
    stats = [s for s in PREVIEW_STATS if s in pool.columns]
    ranked = rank_players(pool, stats).reset_index(drop=True)
    shades = shade_levels(ranked, stats)
    rows = []
    for i, row in ranked.head(PREVIEW_ROWS).iterrows():
        rows.append({
            "name": row["player_name"],
            "team": row["team_abbr"],
            "positions": row["display_position"],
            "cells": [(int(row[s]), int(shades.at[i, s])) for s in stats],
        })
    return {
        "stats": [PREVIEW_ABBREV[s] for s in stats],
        "rows": rows,
        "pool_size": len(ranked),
    }


@router.get("/")
def home(
    request: Request,
    current_user: CurrentUser | None = Depends(optional_user),
    db=Depends(db_dep),
):
    if current_user is None:
        return templates.TemplateResponse(
            request,
            "home.html",
            {"leagues": None, "preview": landing_preview(), **shell_context(None)},
        )

    session = make_session(current_user.access_token)
    all_leagues = get_user_hockey_leagues(session)

    if all_leagues:
        current_season = max(lg["season"] for lg in all_leagues)
        leagues = [lg for lg in all_leagues if lg["season"] == current_season]
    else:
        leagues = []

    selected_key = get_league_key(db, current_user.session_id)
    selected_league_name = next(
        (lg["league_name"] for lg in leagues if lg["league_key"] == selected_key),
        None,
    ) if selected_key else None

    return templates.TemplateResponse(
        request,
        "home.html",
        {
            "leagues": leagues,
            "selected_key": selected_key,
            **shell_context(current_user, league_name=selected_league_name),
        },
    )


@router.post("/leagues/select")
def select_league(
    league_key: str = Form(...),
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    db.execute(
        "UPDATE user_sessions SET league_key = ? WHERE session_id = ?",
        (league_key, current_user.session_id),
    )
    db.commit()
    # Picking a league is a means to an end: go straight to the Leaderboard.
    return RedirectResponse("/overview", status_code=302)
