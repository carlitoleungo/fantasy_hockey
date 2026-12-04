"""My season: how the signed-in team has changed week to week.

Everything comes from the weekly team totals in the matchups cache (get_matchups
refreshes it the same way the Overview does), so the page adds no Yahoo calls of its own.
"""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from analysis.season import completed_weeks, season_table, trend, weekly_history
from analysis.team_scores import rank_shade_levels, stat_columns
from auth.oauth import make_session
from data import demo as demo_module
from data.leagues import get_league_name
from data.matchups import get_matchups
from db.connection import db_dep
from web.middleware.session import CurrentUser, require_user
from web.routes.common import (
    STAT_FALLBACK_ABBREV,
    get_league_key,
    my_team_key,
    shell_context,
    team_name_for_key,
)
from web.templates import templates

router = APIRouter()
public_router = APIRouter()

PHONE_WEEKS = 8  # the heat grid shows the last 8 weeks on phones


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _shade(rank: int | None, n_teams: int) -> int:
    """Shade level 4 (best) .. 1 for a rank among n_teams, like the Leaderboard."""
    if rank is None:
        return 0
    f = (rank - 1) / max(n_teams - 1, 1)
    return 4 if f < 0.25 else 3 if f < 0.5 else 2 if f < 0.75 else 1


def rank_chart(positions: list[int], weeks: list[int], n_teams: int, width: int, height: int) -> dict:
    """SVG geometry for the weekly-rank line: rank 1 at the top, the latest week marked."""
    left, right, top, bottom = 34, 14, 12, 24
    n = len(positions)

    def x(i: int) -> float:
        return left + (i * (width - left - right) / (n - 1) if n > 1 else (width - left - right) / 2)

    def y(r: float) -> float:
        return top + (r - 1) * (height - top - bottom) / max(n_teams - 1, 1)

    third = n_teams / 3
    bands = []
    for lo, hi, shade in ((1, 1 + third, "h3"), (1 + third, 1 + 2 * third, "h2"), (1 + 2 * third, n_teams, "h1")):
        bands.append({"x": left, "y": y(lo) - 6, "w": width - left - right,
                      "h": y(hi) - y(lo) + (12 if hi == n_teams else 0), "fill": shade})
    every = 1 if n <= 10 else 2
    points = [
        {"x": round(x(i), 1), "y": round(y(r), 1), "rank": r, "week": weeks[i],
         "last": i == n - 1, "label": (n - 1 - i) % every == 0}
        for i, r in enumerate(positions)
    ]
    ticks = sorted({1, round(n_teams / 3), round(2 * n_teams / 3), n_teams})
    return {
        "width": width, "height": height,
        "path": " ".join(f"{'L' if i else 'M'}{p['x']} {p['y']}" for i, p in enumerate(points)),
        "points": points,
        "bands": bands,
        "ticks": [{"y": round(y(t) + 4, 1), "label": t} for t in ticks],
        "label_x": left - 8,
        "label_y": height - 5,
    }


def _season_context(df: pd.DataFrame | None, my_team: str | None) -> dict:
    if df is None or df.empty or not my_team:
        return {"has_data": False, "my_team": my_team}
    weeks = completed_weeks(df)
    table = season_table(df, weeks)
    if my_team not in set(table["team_name"]):
        return {"has_data": False, "my_team": my_team}
    n_teams = len(table)
    mine = table[table["team_name"] == my_team].iloc[0]
    history = weekly_history(df, my_team, weeks)
    positions = [h["position"] for h in history]
    hist_weeks = [h["week"] for h in history]
    cols = stat_columns(df)
    recent = positions[-4:]
    rows = []
    for c in cols:
        series = [h["ranks"][c] for h in history]
        rows.append({
            "stat": c,
            "abbr": STAT_FALLBACK_ABBREV.get(c, c),
            "cells": [{"rank": r, "shade": _shade(r, n_teams)} for r in series],
            "trend": trend(series),
        })
    return {
        "has_data": True,
        "my_team": my_team,
        "n_teams": n_teams,
        "position": _ordinal(int(mine["position"])),
        "move": int(mine["move"]),
        "ap": f"{int(mine['ap_w'])}–{int(mine['ap_l'])}–{int(mine['ap_t'])}",
        "recent_avg": sum(recent) / len(recent) if recent else None,
        "recent_trend": trend(positions),
        "weeks": hist_weeks,
        "phone_from": max(0, len(hist_weeks) - PHONE_WEEKS),
        "overall": [{"rank": p, "shade": _shade(p, n_teams)} for p in positions],
        "overall_trend": trend(positions),
        "rows": rows,
        "chart": rank_chart(positions, hist_weeks, n_teams, 1000, 190),
        "chart_phone": rank_chart(positions, hist_weeks, n_teams, 420, 220),
    }


def _render(request: Request, df, my_team: str | None, shell: dict):
    return templates.TemplateResponse(
        request, "season/index.html", {**_season_context(df, my_team), **shell}
    )


@router.get("/season")
def my_season(
    request: Request,
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)
    session = make_session(current_user.access_token)
    shell = shell_context(current_user, league_name=get_league_name(session, league_key))
    df = get_matchups(session, league_key)
    my_team = team_name_for_key(df, my_team_key(current_user, league_key))
    return _render(request, df, my_team, shell)


@public_router.get("/demo/season")
def demo_my_season(request: Request):
    df = demo_module.get_matchups()
    my_team = team_name_for_key(df, demo_module.get_my_team_key())
    return _render(request, df, my_team, shell_context(None, demo=True, league_name="Demo League"))
