from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pandas as pd
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from analysis import player_groups
from analysis.matchup_sim import tally
from analysis.lineup import fit_days, fit_games, starting_slots
from analysis.off_nights import week_strip
from analysis.moves import can_activate
from analysis.outlook import paced_for_roster, player_marks
from analysis.projection import (
    CLOSE_MARGIN,
    compare_projections,
    is_day_to_day,
    is_out,
    is_rate_stat,
    project_team_stats,
    start_share,
)
from analysis.season import category_ranks, completed_weeks, season_table
from analysis.team_scores import lower_is_better_from_categories
from analysis import win_sim
from analysis.win_chance import LEVELS, category_chance, set_chance, weekly_swing
from auth.oauth import make_session
from data import demo as demo_module
from data import players as players_module
from data import roster as roster_module
from data import schedule as schedule_module
from data import scoreboard as scoreboard_module
from data.client import (
    get_all_teams_week_stats,
    get_settings_and_categories,
    get_teams,
)
from data.leagues import get_league_name
from data.matchups import get_cached_matchups
from db.connection import db_dep
from web import outlook as outlook_data
from web.middleware.session import CurrentUser, require_user
from web.routes.common import get_league_key, my_team_key, shell_context
from web.templates import templates

router = APIRouter()
public_router = APIRouter()


@router.get("/projection")
def projection_shell(
    request: Request,
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)
    session = make_session(current_user.access_token)
    selected_league_name = get_league_name(session, league_key)
    teams = get_teams(session, league_key)
    return templates.TemplateResponse(
        request,
        "projection/index.html",
        {
            "teams": teams,
            "my_team_key": my_team_key(current_user, league_key),
            "matchup_url": "/projection/matchup",
            **shell_context(current_user, league_name=selected_league_name),
        },
    )


# ---------------------------------------------------------------------------
# Matchup fragment
# ---------------------------------------------------------------------------

def _add_week_strips(rows, roster, lastmonth_stats, lineup, week_slate, stats, start, end, today,
                     team_games_lastmonth=None):
    """Give each breakdown row a week strip ("days", one box per day of the fantasy week)
    with the nights he'd sit marked "sit": his team plays but the daily lineup is full
    (spec 051). No lineup or a ruled-out player: no sit nights."""
    nights = {}
    if lineup and lineup.get("slots"):
        nights = fit_days(roster, lastmonth_stats, lineup.get("nights") or {}, lineup["slots"], stats,
                          team_games_lastmonth=team_games_lastmonth,
                          team_of=lineup.get("team_of") or (lambda a: a))
    remaining = set((lineup or {}).get("nights") or {})
    for r in rows:
        days = week_strip(schedule_module.to_nhl_abbr(r["team_abbr"]), week_slate, [], start, end, today)
        played = nights.get(r["player_key"])
        if played is not None and r["sits"]:
            for d in days:
                d["sit"] = d["game"] and d["date"] in remaining and d["date"] not in played
        r["days"] = days


def _player_breakdown(roster, lastmonth_stats, games_remaining, enabled_stats, team_games_lastmonth=None,
                      fitted=None):
    """Per-player projected contribution for one team.

    Counting stat → lastmonth / games_played * start share * remaining_games
    (start share is 1 for skaters; see analysis.projection.start_share).
    Rate stat (GAA, SV%) → the lastmonth rate directly (never summed).
    Players ruled out (is_out) project nothing and sort to the bottom.
    `fitted` ({player_key: games in the lineup}, spec 051) replaces team games left;
    "sits" is how many of his team's games he'd sit out because the lineup is full.
    Ports pages/04_week_projection.py:504-527.
    """
    rows = []
    for player in roster:
        team_left = games_remaining.get(player["team_abbr"], 0)
        remaining = team_left
        if fitted is not None and player["player_key"] in fitted:
            remaining = fitted[player["player_key"]]
        lm = lastmonth_stats.get(player["player_key"], {})
        gp = lm.get("games_played", 0)
        out = is_out(player)
        share = start_share(player, gp, team_games_lastmonth) if gp > 0 else 1.0
        stats = {}
        pace = {}
        for stat in enabled_stats:
            if out:
                stats[stat] = 0.0
            elif is_rate_stat(stat):
                stats[stat] = lm.get(stat, 0.0)
            else:
                pace[stat] = (lm.get(stat, 0.0) / gp * share) if gp > 0 else 0.0
                stats[stat] = pace[stat] * remaining
        position = player.get("display_position", "")
        rows.append({
            "player_key": player["player_key"],
            "player_name": player["player_name"],
            "position": position,
            "team_abbr": player.get("team_abbr", ""),
            "games_left": remaining,
            "sits": max(0, team_left - remaining) if not out else 0,
            "stats": stats,
            "pace": pace,
            "is_goalie": "G" in position.split(","),
            "status": player.get("status") or "",
            # Roster slot (C, LW, Util, BN, IR+...), shown apart from the injury tag.
            "slot": player.get("roster_slot") or "",
            # Sits in an IR slot, so scores nothing whatever his status.
            "on_ir": bool(player.get("on_ir")),
            # In an IR slot but no longer injured: could be activated.
            "activate": bool(player.get("on_ir")) and not is_out({"status": player.get("status")}),
            "out": out,
            "dtd": is_day_to_day(player) and not out,
        })
        r = rows[-1]
        # Worth a look on your roster: activate him, he sits a night, he's day-to-day, or
        # he's ruled out but holding a lineup slot.
        r["act"] = bool(r["activate"] or r["sits"] or r["dtd"] or (out and not r["on_ir"]))
    rows.sort(key=lambda r: (not r["out"], r["games_left"]), reverse=True)
    return rows


def _live_matchup_inputs(session, league_key: str, my_team_key: str) -> dict:
    """Fetch everything a week projection needs for `my_team_key` (live).

    Returns the keyword arguments _render_matchup takes, plus "has_matchup". Used by
    the Projection page and by the Waiver Wire's move icons.
    """
    # Independent Yahoo/NHL calls run side by side, in rounds that follow the data
    # they need: settings -> this week and my roster -> opponent roster -> player
    # stats. Same calls as before, so no extra Yahoo cost; the page waits for the
    # slowest call of each round, not the sum of them all.
    today_str = date.today().isoformat()
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_settings = pool.submit(get_settings_and_categories, session, league_key)
        f_teams = pool.submit(get_teams, session, league_key)
        settings, stat_categories = f_settings.result()
        current_week = settings["current_week"]
        enabled_stats = [c["stat_name"] for c in stat_categories if c["is_enabled"]]

        f_scoreboard = pool.submit(scoreboard_module.get_current_matchup, session, league_key, current_week)
        # Live week-to-date for all teams in one bulk call (never per-team).
        f_live = pool.submit(get_all_teams_week_stats, session, league_key, current_week, stat_categories)
        # Today's date excludes players dropped mid-week (04_week_projection:396-398).
        # Fetched with the scoreboard, so a week without a matchup only waits on it.
        f_my_roster = pool.submit(roster_module.get_team_roster, session, my_team_key, date=today_str)
        teams = f_teams.result()
        scoreboard_data = f_scoreboard.result()

        # Resolve opponent from scoreboard matchup pairings (04_week_projection:352-369)
        opponent_key = None
        for m in scoreboard_data["matchups"]:
            if m["team_a_key"] == my_team_key:
                opponent_key = m["team_b_key"]
                break
            elif m["team_b_key"] == my_team_key:
                opponent_key = m["team_a_key"]
                break

        my_team_name = next(
            (t["team_name"] for t in teams if t["team_key"] == my_team_key),
            my_team_key,
        )

        if opponent_key is None:
            return {"has_matchup": False, "current_week": current_week, "my_team_name": my_team_name}

        opponent_name = next(
            (t["team_name"] for t in teams if t["team_key"] == opponent_key),
            opponent_key,
        )

        f_opp_roster = pool.submit(roster_module.get_team_roster, session, opponent_key, date=today_str)
        week_end = date.fromisoformat(scoreboard_data["week_end"])
        week_start = date.fromisoformat(scoreboard_data["week_start"])
        from_date = max(date.today(), week_start)
        # The NHL schedule doesn't depend on the rosters' players, only on the dates.
        # Daily lineup fit (spec 051): the nights left. The whole week's games feed
        # the roster's week strips (same memoised NHL fetch).
        f_nights = pool.submit(schedule_module.get_lineup_nights, from_date, week_end)
        f_slate = pool.submit(schedule_module.get_week_slate, week_start, week_end)
        live_by_key = {row["team_key"]: row for row in f_live.result()}
        my_roster = f_my_roster.result()
        opp_roster = f_opp_roster.result()

        all_player_keys = [p["player_key"] for p in my_roster + opp_roster]
        all_abbrs = list({p["team_abbr"] for p in my_roster + opp_roster if p["team_abbr"]})

        # Bulk last-30-day stats for both rosters at once (batches of 25 internally).
        f_lastmonth = pool.submit(
            players_module.get_players_lastmonth_stats, session, league_key, all_player_keys, stat_categories
        )
        # Projected pace (spec 050): season totals (shared cache, daily) and last season
        # (kept for good). At most one call per 25 players the cache hasn't seen.
        id_to_name = {c["stat_id"]: c["stat_name"] for c in stat_categories if c["is_enabled"]}
        skater_keys = [p["player_key"] for p in my_roster + opp_roster if "G" not in (p.get("display_position") or "").split(",")]
        f_season = pool.submit(outlook_data.live_season_stats, session, skater_keys, id_to_name)
        f_prev = pool.submit(outlook_data.live_prev_stats, session, league_key, skater_keys, id_to_name)
        games_remaining = schedule_module.get_remaining_games(all_abbrs, from_date, week_end)
        # Goalie start shares and the banked GAA/SV% weight (NHL schedule only).
        team_games_lastmonth, games_played_week = schedule_module.get_goalie_schedule_context(
            all_abbrs, week_start, date.today()
        )
        lineup = make_lineup(f_nights.result(), settings.get("roster_positions"))
        week_slate = f_slate.result()
        lastmonth_stats = f_lastmonth.result()
        season_stats = f_season.result()
        prev_stats = f_prev.result()

    my_current = {s: float(live_by_key.get(my_team_key, {}).get(s, 0.0)) for s in enabled_stats}
    opp_current = {s: float(live_by_key.get(opponent_key, {}).get(s, 0.0)) for s in enabled_stats}

    return dict(
        has_matchup=True,
        current_week=current_week,
        week_start=scoreboard_data["week_start"],
        week_end=scoreboard_data["week_end"],
        stat_categories=stat_categories,
        enabled_stats=enabled_stats,
        my_team_name=my_team_name,
        opponent_name=opponent_name,
        opp_team_key=opponent_key,
        my_current=my_current,
        opp_current=opp_current,
        my_roster=my_roster,
        opp_roster=opp_roster,
        lastmonth_stats=lastmonth_stats,
        season_stats=season_stats,
        prev_stats=prev_stats,
        games_remaining=games_remaining,
        team_games_lastmonth=team_games_lastmonth,
        games_played_week=games_played_week,
        lineup=lineup,
        week_slate=week_slate,
        # Cached weekly totals for the swing and season ranks: no Yahoo call here.
        matchups=get_cached_matchups(league_key),
        today=date.today(),
    )


def _matchup_impl(request: Request, session, league_key: str, my_team_key: str, mine: bool = False):
    inputs = _live_matchup_inputs(session, league_key, my_team_key)
    if not inputs.pop("has_matchup"):
        return templates.TemplateResponse(request, "projection/_matchup.html", {"has_matchup": False, **inputs})
    # The move planner only plans moves for the signed-in user's own team.
    return _render_matchup(request, **inputs, waiver_url="/waiver",
                           move_url="/api/projection/move" if mine else None)


def make_lineup(nights: dict | None, roster_positions: list[dict] | None) -> dict | None:
    """The lineup argument project_team_stats and simulate_team take (spec 051), or
    None when either the nights or the league's starting slots are unknown."""
    slots = starting_slots(roster_positions or [])
    if not nights or not slots:
        return None
    return {"nights": nights, "slots": slots, "team_of": schedule_module.to_nhl_abbr}


def schedule_kwargs(inputs: dict) -> dict:
    """The schedule maps project_team_stats takes beyond games left (goalie start
    shares, banked GAA/SV% weight), from matchup inputs."""
    return {
        "team_games_lastmonth": inputs.get("team_games_lastmonth"),
        "games_played_week": inputs.get("games_played_week"),
        "lineup": inputs.get("lineup"),
    }


def projected_lastmonth(inputs: dict) -> dict[str, dict]:
    """The inputs' last-30 rows rewritten to projected pace (spec 050), so every
    projection of the matchup (page, preview, move icons) uses the same rates."""
    return paced_for_roster(
        inputs["lastmonth_stats"], inputs["my_roster"] + inputs["opp_roster"],
        inputs.get("season_stats"), inputs.get("prev_stats"), inputs["stat_categories"],
    )


def week_projection(inputs: dict) -> dict | None:
    """Projected week totals for both teams plus what win chance needs, from the
    inputs _live_matchup_inputs (or the demo) assembles. None without a matchup or
    without cached weekly totals for the swing. Day-to-day players count."""
    if not inputs.get("has_matchup", True):
        return None
    matchups = inputs.get("matchups")
    if matchups is None or matchups.empty:
        return None
    cats = inputs["stat_categories"]
    lower = lower_is_better_from_categories(cats)
    sched = schedule_kwargs(inputs)
    paced = projected_lastmonth(inputs)
    mine = project_team_stats(inputs["my_current"], inputs["my_roster"], paced,
                              inputs["games_remaining"], cats, **sched)
    theirs = project_team_stats(inputs["opp_current"], inputs["opp_roster"], paced,
                                inputs["games_remaining"], cats, **sched)
    weeks = [w for w in completed_weeks(matchups) if w < inputs["current_week"]] or completed_weeks(matchups)
    dates = _week_dates(inputs["week_start"], inputs["week_end"], inputs.get("today"))
    stats = [c["stat_name"] for c in cats if c["is_enabled"]]
    return {
        "mine": mine,
        "theirs": theirs,
        # The opponent's simulated weeks, for the add/drop preview's win chances.
        "stats": stats,
        "theirs_sims": win_sim.simulate_team(
            inputs["opp_current"], inputs["opp_roster"], paced,
            inputs["games_remaining"], stats, **sched,
        ),
        "swing": weekly_swing(matchups, weeks),
        "days": dates["days_to_play"],
        "lower": lower,
    }


def _fmt_stat(name: str, value) -> str:
    """Projected totals: counting stats one decimal, GAA-style rates two, SV% three."""
    v = float(value) + 0.0  # + 0.0 turns -0.0 into 0.0
    if v != v:
        return "—"  # NaN: a rate stat (GAA, SV%) with no games behind it
    if not is_rate_stat(name):
        if round(v, 1) == 0:
            v = 0.0  # a tiny negative projection would print as "-0.0"
        return f"{v:.1f}"
    lower = name.lower()
    if "%" in name or "percentage" in lower:
        return f"{v:.3f}"
    return f"{v:.2f}"


def _week_dates(week_start: str, week_end: str, today: date | None = None) -> dict:
    """Display pieces for the matchup line: 'Jan 5 – Jan 11' and, mid-week, days left.

    `days_to_play` is what the win chance uses: the whole week before it starts,
    0 once it has ended."""
    start = date.fromisoformat(week_start)
    end = date.fromisoformat(week_end)
    today = today or date.today()

    def short(d: date) -> str:
        return f"{d:%b} {d.day}"

    days_left = (end - today).days + 1 if start <= today <= end else None
    if days_left is not None:
        days_to_play = days_left
    else:
        days_to_play = (end - start).days + 1 if today < start else 0
    return {
        "week_range": f"{short(start)} – {short(end)}",
        "days_left": days_left,
        "days_to_play": days_to_play,
        "today_label": f"{today:%a}",
    }


def _working(breakdown: list[dict], banked: dict, stats: list[str], top: int = 3) -> dict:
    """"Show the working" for each counting stat: the top contributors (pace x games
    left = rest of week), how many more, and the banked week-to-date total."""
    out = {}
    for stat in stats:
        if is_rate_stat(stat):
            continue
        live = [p for p in breakdown if not p["out"] and p["games_left"]]
        live.sort(key=lambda p: p["stats"].get(stat, 0.0), reverse=True)
        lead = [
            {"name": p["player_name"], "pace": p["pace"].get(stat, 0.0),
             "games": p["games_left"], "total": p["stats"].get(stat, 0.0)}
            for p in live[:top] if p["stats"].get(stat, 0.0) != 0
        ]
        to_come = sum(p["stats"].get(stat, 0.0) for p in live)
        rest = to_come - sum(r["total"] for r in lead)
        out[stat] = {
            "lead": lead,
            "more": max(0, len(live) - len(lead)),
            "rest": rest,
            "banked": banked.get(stat, 0.0),
            "to_come": to_come,
        }
    return out


def _render_matchup(
    request: Request,
    *,
    current_week,
    week_start,
    week_end,
    stat_categories,
    enabled_stats,
    my_team_name,
    opponent_name,
    my_current,
    opp_current,
    my_roster,
    opp_roster,
    lastmonth_stats,
    games_remaining,
    matchups: pd.DataFrame | None = None,
    today: date | None = None,
    waiver_url: str = "/waiver",
    team_games_lastmonth: dict | None = None,
    games_played_week: dict | None = None,
    season_stats: dict | None = None,
    prev_stats: dict | None = None,
    opp_team_key: str | None = None,
    move_url: str | None = None,
    lineup: dict | None = None,
    week_slate: dict | None = None,
):
    """Project both teams, tally categories, and render the matchup fragment.

    Shared by the live (`_matchup_impl`) and demo compute paths — both assemble
    the same resolved inputs (rosters, last-30 stats, games remaining, live
    week-to-date) and hand them here for identical compute + render.
    """
    lower = lower_is_better_from_categories(stat_categories)
    dates = _week_dates(week_start, week_end, today)

    # Projected pace (spec 050) replaces last-30 pace for skaters; running hot/cold
    # marks compare it with season pace, top half judged across both rosters.
    raw_lastmonth = lastmonth_stats
    lastmonth_stats = paced_for_roster(raw_lastmonth, my_roster + opp_roster, season_stats, prev_stats, stat_categories)
    marks = player_marks(my_roster + opp_roster, season_stats, raw_lastmonth, prev_stats,
                         stat_categories, enabled_stats)

    # Win chance needs the league's weekly swing; season ranks feed the strip. Both
    # come from cached weekly totals, so without them the page just leaves them out.
    swing, ranks, n_teams = None, {}, 0
    if matchups is not None and not matchups.empty:
        weeks = [w for w in completed_weeks(matchups) if w < current_week] or completed_weeks(matchups)
        swing = weekly_swing(matchups, weeks)
        season = season_table(matchups, weeks, lower)
        n_teams = len(season)
        if my_team_name in set(season["team_name"]):
            ranks = category_ranks(season, my_team_name, enabled_stats, lower)

    def outcome(skip_day_to_day: bool) -> dict:
        """Projected comparison and tally, counting or leaving out DTD/GTD players."""
        sched = {"team_games_lastmonth": team_games_lastmonth, "games_played_week": games_played_week,
                 "lineup": lineup}
        my_projected = project_team_stats(
            my_current, my_roster, lastmonth_stats, games_remaining, stat_categories,
            skip_day_to_day=skip_day_to_day, **sched,
        )
        opp_projected = project_team_stats(
            opp_current, opp_roster, lastmonth_stats, games_remaining, stat_categories,
            skip_day_to_day=skip_day_to_day, **sched,
        )
        comparison = compare_projections(
            my_projected, opp_projected, stat_categories, lower_is_better=lower
        )
        # Tally: map "team_a"/"team_b"/"Tie" to names (04_week_projection:457-469).
        sim_rows = [
            {
                "category": r["category"],
                "team_a": r["team_a"],
                "team_b": r["team_b"],
                "winner": my_team_name if r["winner"] == "team_a"
                          else (opponent_name if r["winner"] == "team_b" else "Tie"),
            }
            for r in comparison
        ]
        counts = tally(pd.DataFrame(sim_rows), my_team_name, opponent_name)
        # Win chances from simulating every player's remaining games (analysis/win_sim).
        # A rate stat the simulation doesn't model falls back to the swing formula.
        days = dates["days_to_play"]
        sim_kw = dict(skip_day_to_day=skip_day_to_day, **sched)
        my_sims = win_sim.simulate_team(my_current, my_roster, lastmonth_stats, games_remaining,
                                        enabled_stats, **sim_kw)
        opp_sims = win_sim.simulate_team(opp_current, opp_roster, lastmonth_stats, games_remaining,
                                         enabled_stats, **sim_kw)
        per_cat, week_chance = win_sim.chances(my_sims, opp_sims, enabled_stats, lower, days)
        my_range = win_sim.ranges(my_sims, enabled_stats)
        opp_range = win_sim.ranges(opp_sims, enabled_stats)
        for r in comparison:
            cat = r["category"]
            p = per_cat.get(cat)
            if p is None and swing:
                p = category_chance(r["team_a"], r["team_b"], swing.get(cat), days, cat in lower)
            set_chance(r, p)
            r["range_a"], r["range_b"] = my_range.get(cat), opp_range.get(cat)
        # Targets: weak spots over the season (bottom third) that are still in play
        # this week (Protect or Chase). They feed "Find pickups".
        weak_from = -(-2 * n_teams // 3)  # ceil(2n/3)
        targets = [
            r["category"] for r in comparison
            if ranks.get(r["category"], 0) >= weak_from > 0
            and (r.get("level") or {}).get("key") in ("protect", "chase")
        ]
        return {
            "week_chance": week_chance,
            "targets": targets,
            # Find pickups never suggests chasing a luck category (Shutouts).
            "pickups": player_groups.suggestable(targets),
            "comparison": comparison,
            "my_wins": counts[my_team_name],
            "ties": counts["Tie"],
            "opp_wins": counts[opponent_name],
        }

    # Both versions are rendered and the DTD toggle switches between them in the
    # browser, so flipping it costs no Yahoo calls. One toggle, both teams.
    dtd_count = sum(1 for p in my_roster + opp_roster if is_day_to_day(p) and not is_out(p))
    outcomes = {"count": outcome(False)}
    if dtd_count:
        outcomes["skip"] = outcome(True)

    fit_kw = dict(team_games_lastmonth=team_games_lastmonth, games_remaining=games_remaining)
    my_fit = fit_games(my_roster, lastmonth_stats, lineup, enabled_stats, **fit_kw)
    opp_fit = fit_games(opp_roster, lastmonth_stats, lineup, enabled_stats, **fit_kw)
    my_breakdown = _player_breakdown(my_roster, lastmonth_stats, games_remaining, enabled_stats, team_games_lastmonth, my_fit)
    opp_breakdown = _player_breakdown(opp_roster, lastmonth_stats, games_remaining, enabled_stats, team_games_lastmonth, opp_fit)
    if week_slate:
        start, end = date.fromisoformat(week_start), date.fromisoformat(week_end)
        for roster, rows in ((my_roster, my_breakdown), (opp_roster, opp_breakdown)):
            _add_week_strips(rows, roster, lastmonth_stats, lineup, week_slate, enabled_stats,
                             start, end, today or date.today(), team_games_lastmonth)

    # Roster-breakdown columns, split by Yahoo's stat group so goalie-only
    # categories never render against skaters (and vice versa). `name` keys
    # into each player's stats dict; `abbr` is the column header.
    # Yahoo's position types say which group a category counts for ("P", "G",
    # or both, e.g. Assists); the stat group is the fallback when they're absent.
    def applies_to(c: dict, pos_type: str) -> bool:
        types = c.get("position_types")
        if types:
            return pos_type in types
        return (c["stat_group"] == "goaltending") == (pos_type == "G")

    enabled_categories = [c for c in stat_categories if c["is_enabled"]]
    skater_columns = [
        {"name": c["stat_name"], "abbr": c.get("abbreviation", c["stat_name"])}
        for c in enabled_categories if applies_to(c, "P")
    ]
    goalie_columns = [
        {"name": c["stat_name"], "abbr": c.get("abbreviation", c["stat_name"])}
        for c in enabled_categories if applies_to(c, "G")
    ]

    abbr = {c["stat_name"]: c.get("abbreviation", c["stat_name"]) for c in stat_categories}

    return templates.TemplateResponse(
        request,
        "projection/_matchup.html",
        {
            "has_matchup": True,
            "current_week": current_week,
            **dates,
            "ranks": ranks,
            "waiver_url": waiver_url,
            "levels": [{"key": k, "icon": i, "label": lab} for k, _, i, lab in LEVELS],
            "n_teams": n_teams,
            "working": _working(my_breakdown, my_current, enabled_stats),
            "abbr": abbr,
            "fmt": _fmt_stat,
            "is_rate_stat": is_rate_stat,
            "close_pct": round(CLOSE_MARGIN * 100),
            "my_team_name": my_team_name,
            "opponent_name": opponent_name,
            "outcomes": outcomes,
            "dtd_count": dtd_count,
            "skater_columns": skater_columns,
            "goalie_columns": goalie_columns,
            "my_breakdown": my_breakdown,
            "opp_breakdown": opp_breakdown,
            "marks": marks,
            "any_hot": any(m["player"] == "hot" for m in marks.values()),
            "move_url": move_url,
            "can_activate": {p["player_key"] for p in my_roster if can_activate(p)},
        },
    )


@router.get("/projection/matchup")
def projection_matchup(
    request: Request,
    team_key: str | None = None,
    current_user: CurrentUser = Depends(require_user),
    db=Depends(db_dep),
):
    league_key = get_league_key(db, current_user.session_id)
    if not league_key:
        return RedirectResponse("/", status_code=302)
    selected = team_key
    if not selected:
        return RedirectResponse("/projection", status_code=302)
    session = make_session(current_user.access_token)
    mine = selected == my_team_key(current_user, league_key)
    return _matchup_impl(request, session, league_key, selected, mine=mine)


# ---------------------------------------------------------------------------
# Demo routes (no auth required)
# ---------------------------------------------------------------------------

@public_router.get("/demo/projection")
def demo_projection_shell(request: Request):
    ctx = demo_module.get_projection_context()
    return templates.TemplateResponse(
        request,
        "projection/index.html",
        {
            "teams": ctx.get("teams", []),
            "my_team_key": demo_module.get_my_team_key(),
            "matchup_url": "/demo/projection/matchup",
            **shell_context(None, demo=True, league_name="Demo League"),
        },
    )


@public_router.get("/demo/projection/matchup")
def demo_projection_matchup(
    request: Request,
    team_key: str | None = None,
):
    selected = team_key
    if not selected:
        return RedirectResponse("/demo/projection", status_code=302)
    mine = (selected or demo_module.get_my_team_key()) == demo_module.get_my_team_key()
    return _render_matchup(request, **demo_matchup_inputs(selected), waiver_url="/demo/waiver",
                           move_url="/demo/api/projection/move" if mine else None)


def demo_matchup_inputs(selected: str | None = None) -> dict:
    """The demo counterpart of _live_matchup_inputs: the fixed demo pair, from the
    snapshot. `selected` picks which side is "mine" (default: the demo team)."""
    selected = selected or demo_module.get_my_team_key()
    ctx = demo_module.get_projection_context()
    pair = demo_module.get_projection_pair_data()

    stat_categories = ctx["stat_categories"]
    enabled_stats = [c["stat_name"] for c in stat_categories if c["is_enabled"]]
    scoreboard = ctx["scoreboard"]
    teams = ctx["teams"]
    live_by_key = {row["team_key"]: row for row in ctx["live_stats_rows"]}
    lastmonth_stats = pair["lastmonth_stats"]
    games_remaining = pair["games_remaining"]

    # Fixed demo matchup: resolve the pair directly (no scoreboard loop). The
    # selector only offers the two teams in the pair; swap orderings so the
    # roster breakdowns stay correct whichever side is selected.
    if selected == pair["opp_team_key"]:
        my_team_key = pair["opp_team_key"]
        opponent_key = pair["my_team_key"]
        my_roster = pair["opp_roster"]
        opp_roster = pair["my_roster"]
    else:
        my_team_key = pair["my_team_key"]
        opponent_key = pair["opp_team_key"]
        my_roster = pair["my_roster"]
        opp_roster = pair["opp_roster"]

    my_team_name = next(
        (t["team_name"] for t in teams if t["team_key"] == my_team_key), my_team_key
    )
    opponent_name = next(
        (t["team_name"] for t in teams if t["team_key"] == opponent_key), opponent_key
    )

    my_current = {s: float(live_by_key.get(my_team_key, {}).get(s, 0.0)) for s in enabled_stats}
    opp_current = {s: float(live_by_key.get(opponent_key, {}).get(s, 0.0)) for s in enabled_stats}

    return dict(
        current_week=ctx["current_week"],
        week_start=scoreboard["week_start"],
        week_end=scoreboard["week_end"],
        stat_categories=stat_categories,
        enabled_stats=enabled_stats,
        my_team_name=my_team_name,
        opponent_name=opponent_name,
        my_current=my_current,
        opp_current=opp_current,
        my_roster=my_roster,
        opp_roster=opp_roster,
        lastmonth_stats=lastmonth_stats,
        season_stats=outlook_data.demo_season_stats(),
        prev_stats=outlook_data.demo_prev_stats(),
        games_remaining=games_remaining,
        team_games_lastmonth=demo_module.get_team_games_lastmonth(),
        # Shown as Monday: no games played yet, so nothing banked to blend.
        games_played_week={},
        # Daily lineup fit (spec 051) over the demo week's remaining nights.
        lineup=make_lineup(demo_module.load_week_slates()["remaining"], demo_module.get_roster_positions()),
        week_slate=demo_module.load_week_slates()["full"],
        # The demo snapshot was taken at the start of its week: show it as Monday.
        matchups=demo_module.get_matchups(),
        today=date.fromisoformat(scoreboard["week_start"]),
    )
