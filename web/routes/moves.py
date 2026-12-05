"""
Move planner (Projection): tap Activate on a healthy player in an IR slot, or tap any
other player of yours, and a sheet shows what the move does to this week's or next
week's projected totals and win chance. Design: option B of the compare/move mockups
(Carlin, 2026-12-05), https://claude.ai/artifact/ExmsWwRPQxVV4ej874pnkA.

This week reuses the Waiver Wire's cached week inputs (no new Yahoo calls). Next week
needs next week's opponent: the scoreboard for that week, their roster and their
players' last-30 stats, about three Yahoo calls, made only when Next week is opened
and kept for 10 minutes (Carlin OK'd them on 2026-12-05: next week's win chance is
important).
"""

from __future__ import annotations

import logging
import time
from datetime import date

import requests
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse

from analysis import moves, win_sim
from analysis.lineup import fit_days
from analysis.off_nights import off_nights, week_strip
from analysis.outlook import paced_for_roster
from analysis.projection import is_rate_stat, project_team_stats
from auth.oauth import make_session
from data import demo as demo_module
from data import players as players_module
from data import roster as roster_module
from data import schedule as schedule_module
from data import scoreboard as scoreboard_module
from data.client import get_teams
from db.connection import db_dep
from web import outlook as outlook_data
from web.middleware.session import CurrentUser, require_user
from web.routes.common import STAT_FALLBACK_ABBREV, get_league_key, my_team_key
from web.routes.projection import (
    demo_matchup_inputs,
    projected_lastmonth,
    schedule_kwargs,
    week_projection,
)
from web.routes.waiver import _cached_week
from web.templates import templates

logger = logging.getLogger(__name__)

router = APIRouter()
public_router = APIRouter()

# Rows shown before "N more" in the drop list.
TOP_DROPS = 5


# ---------------------------------------------------------------------------
# Weeks: compare_rosters' keyword arguments for this week and next week
# ---------------------------------------------------------------------------

def this_week(inputs: dict, proj: dict) -> dict:
    return dict(
        current=inputs["my_current"],
        theirs=proj["theirs"],
        lastmonth_stats=projected_lastmonth(inputs),
        games=inputs["games_remaining"],
        stat_categories=inputs["stat_categories"],
        swing=proj["swing"],
        days=proj["days"],
        lower=proj["lower"],
        theirs_sims=proj.get("theirs_sims"),
        **schedule_kwargs(inputs),
    )


def next_week(inputs: dict, proj: dict, nxt: dict) -> dict:
    """Next week from nothing banked: my roster and next week's opponent (if known)
    over their games that week. `nxt` is what _live_next / _demo_next return."""
    cats = inputs["stat_categories"]
    stats = [c["stat_name"] for c in cats if c["is_enabled"]]
    opp = nxt.get("opp_roster") or []
    paced = {
        **projected_lastmonth(inputs),
        **paced_for_roster(nxt.get("opp_lastmonth") or {}, opp, nxt.get("opp_season"), nxt.get("opp_prev"), cats),
    }
    abbrs = sorted({p["team_abbr"] for p in inputs["my_roster"] + opp if p.get("team_abbr")})
    games = schedule_module.count_games(abbrs, nxt["slate"])
    lineup = inputs.get("lineup")
    if lineup:
        lineup = {**lineup, "nights": nxt["slate"]}  # next week's nights, same slots
    sched = {"team_games_lastmonth": inputs.get("team_games_lastmonth"), "games_played_week": None,
             "lineup": lineup}
    theirs = sims = None
    if opp:
        theirs = project_team_stats({}, opp, paced, games, cats, **sched)
        sims = win_sim.simulate_team({}, opp, paced, games, stats, **sched)
    start, end = date.fromisoformat(nxt["week_start"]), date.fromisoformat(nxt["week_end"])
    return dict(
        current={},
        theirs=theirs,
        lastmonth_stats=paced,
        games=games,
        stat_categories=cats,
        swing=proj["swing"],
        days=(end - start).days + 1,
        lower=proj["lower"],
        theirs_sims=sims,
        **sched,
    )


# ---------------------------------------------------------------------------
# Shared compute + render (live and demo)
# ---------------------------------------------------------------------------

def _strips(roster: list[dict], slate: dict, start: date, end: date, today: date) -> dict[str, list[dict]]:
    nights = off_nights(slate, start, end)
    abbrs = {p.get("team_abbr", "") for p in roster}
    return {a: week_strip(schedule_module.to_nhl_abbr(a), slate, nights, start, end, today) for a in abbrs if a}


def _move_impl(
    request: Request,
    *,
    inputs: dict | None,
    proj: dict | None,
    nxt_fn,
    this_slate_fn,
    activate: str | None,
    drop: str | None,
    h: str,
    move_url: str,
    waiver_url: str,
    yahoo_url: str | None,
):
    h = "nw" if h == "nw" else "tw"
    ctx = {"available": False, "move_url": move_url, "h": h, "yahoo_url": yahoo_url, "waiver_url": waiver_url}
    if inputs is None or proj is None:
        return templates.TemplateResponse(request, "projection/_move.html", ctx)
    roster = inputs["my_roster"]
    by_key = {p["player_key"]: p for p in roster}
    target = by_key.get(activate) if activate else None
    if target is not None and not moves.can_activate(target):
        target = None
    dropped = by_key.get(drop) if drop else None
    if target is None and (dropped is None or dropped.get("on_ir")):
        return templates.TemplateResponse(request, "projection/_move.html", ctx)

    today = inputs.get("today") or date.today()
    if h == "nw":
        nxt = nxt_fn()
        if nxt is None:
            ctx["no_next_week"] = True
            h = ctx["h"] = "tw"
    if h == "nw":
        week = next_week(inputs, proj, nxt)
        start, end = date.fromisoformat(nxt["week_start"]), date.fromisoformat(nxt["week_end"])
        slate = nxt["slate"]
        opponent = nxt.get("opponent_name") or ""
        strip_today = today
    else:
        week = this_week(inputs, proj)
        start, end = date.fromisoformat(inputs["week_start"]), date.fromisoformat(inputs["week_end"])
        slate = this_slate_fn()
        opponent = inputs.get("opponent_name", "")
        strip_today = today
    strips = _strips(roster, slate, start, end, strip_today)
    cats = inputs["stat_categories"]
    abbrev = {**STAT_FALLBACK_ABBREV, **{c["stat_name"]: c["abbreviation"] for c in cats if c.get("abbreviation")}}
    tg = week.get("team_games_lastmonth")

    # Daily lineup fit (spec 051) for the roster as shown (the activated player in):
    # nights a player would sit are hatched on his strip and left out of his line.
    lineup = week.get("lineup")
    shown = moves.roster_after(roster, target["player_key"] if target else None)
    fit = None
    if lineup:
        fit = fit_days(shown, week["lastmonth_stats"], lineup["nights"], lineup["slots"],
                       [c["stat_name"] for c in cats if c["is_enabled"]], team_games_lastmonth=tg,
                       team_of=lineup["team_of"])

    def row(p: dict, columns: list[dict]) -> dict:
        in_lineup = set(fit[p["player_key"]]) if fit is not None and p["player_key"] in fit else None
        strip = strips.get(p.get("team_abbr", ""), [])
        if in_lineup is not None:
            nights = set(lineup["nights"])
            strip = [{**d, "sit": d["game"] and d["date"] in nights and d["date"] not in in_lineup} for d in strip]
        line = moves.player_line(p, week["lastmonth_stats"], week["games"], [c["name"] for c in columns], tg,
                                 n_games=len(in_lineup) if in_lineup is not None else None)
        return {
            "player_key": p["player_key"],
            "player_name": p.get("player_name", ""),
            "position": p.get("display_position", ""),
            "team_abbr": p.get("team_abbr", ""),
            "slot": p.get("roster_slot") or ("IR" if p.get("on_ir") else ""),
            "games": int(week["games"].get(p.get("team_abbr", ""), 0) or 0),
            "strip": strip,
            "line": line,
        }

    if target is not None:
        columns = moves.columns_for(target, cats)
        options = moves.drop_options(roster, week, target["player_key"])
        if not options:
            return templates.TemplateResponse(request, "projection/_move.html", ctx)
        keys = [o["player_key"] for o in options]
        pick = drop if drop in keys else keys[0]
        result = next(o["result"] for o in options if o["player_key"] == pick)
        cands = []
        for o in options:
            r = row(by_key[o["player_key"]], columns)
            r["week_after"] = o["week_after"]
            cands.append(r)
        # Shade each column across the drops shown (more = darker = costlier to drop).
        lower = week["lower"]
        for c in columns:
            if is_rate_stat(c["name"]):
                continue
            lv = moves.shade_levels([r["line"].get(c["name"]) for r in cands], c["name"] in lower)
            for r, k in zip(cands, lv):
                r.setdefault("shade", {})[c["name"]] = k
        tgt = row(target, columns)
        ctx.update(mode="activate", target=tgt, columns=columns, candidates=cands,
                   pick=pick, top=TOP_DROPS,
                   any_sit=any(d.get("sit") for r in [tgt, *cands] for d in r["strip"]))
    else:
        result = moves.preview(roster, week, drop_key=dropped["player_key"])
        ctx.update(mode="drop", target=row(dropped, []), columns=[], candidates=[], pick=dropped["player_key"])

    ctx.update(
        available=True,
        h=h,
        result=result,
        week_before=result["week_before"],
        week_range=f"{start:%b} {start.day} – {end:%b} {end.day}",
        opponent_name=opponent,
        stat_abbrev=abbrev,
        is_rate_stat=is_rate_stat,
        activate_key=target["player_key"] if target else None,
    )
    return templates.TemplateResponse(request, "projection/_move.html", ctx)


# ---------------------------------------------------------------------------
# Live
# ---------------------------------------------------------------------------

_NEXT_TTL_SECONDS = 600
# (league, team, week) -> (fetched at, next-week bundle or None). In memory, per copy
# of the app: a speed-up that is safe to lose (CLAUDE.md rule 5).
_next_cache: dict[tuple[str, str, int], tuple[float, dict | None]] = {}


def _live_next(session, league_key: str, team_key: str, inputs: dict) -> dict | None:
    """Next week's dates, whole-league slate and opponent (roster, last-30, season and
    last-season stats). None when there is no next week (end of season)."""
    week = int(inputs["current_week"]) + 1
    key = (league_key, team_key, week)
    hit = _next_cache.get(key)
    if hit and time.time() - hit[0] < _NEXT_TTL_SECONDS:
        return hit[1]
    try:
        sb = scoreboard_module.get_current_matchup(session, league_key, week)
    except ValueError:
        _next_cache[key] = (time.time(), None)  # no such week: the season is over
        return None
    opp_key = None
    for m in sb["matchups"]:
        if m["team_a_key"] == team_key:
            opp_key = m["team_b_key"]
        elif m["team_b_key"] == team_key:
            opp_key = m["team_a_key"]
    start, end = date.fromisoformat(sb["week_start"]), date.fromisoformat(sb["week_end"])
    out = {
        "week_start": sb["week_start"],
        "week_end": sb["week_end"],
        "slate": schedule_module.get_week_slates(start, end)["full"],
        "opp_roster": [],
    }
    if opp_key:
        cats = inputs["stat_categories"]
        id_to_name = {c["stat_id"]: c["stat_name"] for c in cats if c["is_enabled"]}
        if opp_key == inputs.get("opp_team_key"):  # same opponent two weeks running
            opp_roster = inputs["opp_roster"]
            lm = inputs["lastmonth_stats"]
        else:
            opp_roster = roster_module.get_team_roster(session, opp_key, date=date.today().isoformat())
            lm = players_module.get_players_lastmonth_stats(
                session, league_key, [p["player_key"] for p in opp_roster], cats)
        skaters = [p["player_key"] for p in opp_roster if "G" not in (p.get("display_position") or "").split(",")]
        out.update(
            opp_roster=opp_roster,
            opp_lastmonth=lm,
            opp_season=outlook_data.live_season_stats(session, skaters, id_to_name),
            opp_prev=outlook_data.live_prev_stats(session, league_key, skaters, id_to_name),
            opponent_name=next((t["team_name"] for t in get_teams(session, league_key) if t["team_key"] == opp_key), ""),
        )
    _next_cache[key] = (time.time(), out)
    return out


@router.get("/api/projection/move")
def projection_move(
    request: Request,
    activate: str | None = Query(None),
    drop: str | None = Query(None),
    h: str = Query("tw"),
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)
    session = make_session(current_user.access_token)
    team_key = my_team_key(current_user, league_key)
    inputs, proj = _cached_week(session, league_key, team_key) if team_key else (None, None)

    def nxt_fn():
        try:
            return _live_next(session, league_key, team_key, inputs)
        except (requests.RequestException, ValueError, KeyError):
            logger.warning("next week unavailable for %s", league_key, exc_info=True)
            return None

    def this_slate():
        return schedule_module.get_week_slates(
            date.fromisoformat(inputs["week_start"]), date.fromisoformat(inputs["week_end"]))["full"]

    league_id = league_key.split(".l.")[-1]
    return _move_impl(
        request, inputs=inputs, proj=proj, nxt_fn=nxt_fn, this_slate_fn=this_slate,
        activate=activate, drop=drop, h=h, move_url="/api/projection/move", waiver_url="/waiver",
        yahoo_url=f"https://hockey.fantasysports.yahoo.com/hockey/{league_id}",
    )


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------

def _demo_next(inputs: dict) -> dict:
    """Demo counterpart of _live_next: the snapshot has no next week, so it replays
    the demo week's schedule a week later against the same opponent."""
    slate, start, end = demo_module.load_next_week_slate()
    return {
        "week_start": start.isoformat(),
        "week_end": end.isoformat(),
        "slate": slate,
        "opp_roster": inputs["opp_roster"],
        "opp_lastmonth": inputs["lastmonth_stats"],
        "opp_season": inputs.get("season_stats"),
        "opp_prev": inputs.get("prev_stats"),
        "opponent_name": inputs.get("opponent_name", ""),
    }


@public_router.get("/demo/api/projection/move")
def demo_projection_move(
    request: Request,
    activate: str | None = Query(None),
    drop: str | None = Query(None),
    h: str = Query("tw"),
):
    inputs = demo_matchup_inputs()
    proj = week_projection(inputs)
    return _move_impl(
        request, inputs=inputs, proj=proj, nxt_fn=lambda: _demo_next(inputs),
        this_slate_fn=lambda: demo_module.load_week_slates()["full"],
        activate=activate, drop=drop, h=h, move_url="/demo/api/projection/move",
        waiver_url="/demo/waiver", yahoo_url=None,
    )
