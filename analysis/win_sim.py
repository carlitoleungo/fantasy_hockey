"""
Win chances by simulating the rest of the week, player by player.

Each rostered player's remaining games are drawn at random from his per-game rates,
N_SIMS times; both teams' totals (banked + simulated) are compared category by
category. A category's chance is how often I win it (a tie counts half), and the
week chance is how often I win more categories than the opponent. Because one
simulated week produces every category together, linked categories (goals, points,
power-play points, shots) rise and fall together, which the independent-category
formula in analysis/win_chance.py could not capture.

Backtested on two seasons of a real league and twenty simulated ones
(docs/DECISIONS.md, "Win chance by player simulation"). Pure numpy; no API calls.

Per game, for a skater:
  Goals, Assists ~ Poisson; Points = Goals + Assists; Power-play points ~ a binomial
  share of Points; Shots on goal = Goals + Poisson(rest); Penalty minutes ~ a lumpier
  gamma-Poisson (variance about 4x the mean); Plus/minus ~ Normal around its rate,
  moved by the points drawn; any other counting stat ~ Poisson.
For a goalie, per team game: starts with his start share; given a start, goals
against ~ Poisson(GAA), shots against ~ Poisson, a win more likely the fewer goals
he allows, a shutout when he wins allowing none.

Early in the week the raw simulation is overconfident (it can't see lineup moves,
injuries or role changes), so chances are widened by a temperature that shrinks to
nothing by the last day: p' = Phi(Phi^-1(p) / c(days left)). See `widen`.
"""

from __future__ import annotations

import math
import zlib

import numpy as np

from analysis.lineup import fit_games
from analysis.projection import is_out, start_share

N_SIMS = 500
SEED = 20261205  # fixed: the same inputs give the same chances on every page load

# Shots a goalie faces per start when the league doesn't track saves (SV% only).
SHOTS_PER_START = 28.0
# Plus/minus per game: spread around the player's rate, and how much each point
# drawn above his points rate lifts it (from NHL game logs, 2023-24).
PM_SD = 1.1
PM_PER_POINT = 0.6
PIM_DISPERSION = 3.0  # gamma-Poisson: variance = mean x (1 + PIM_DISPERSION)
WIN_PER_GOAL = 0.17   # a goal allowed above his average cuts the win chance this much

# Temperature by days left: c = 1 + k x (days left - 1) / 6, so c = 1 on the last
# day and 1 + k with a full week to go. c > 1 pulls a chance toward 50 %. k fitted
# by log loss on two seasons of a real league (740 week, 10,360 category outcomes);
# the one-parameter rule kept ~90 % of a per-day fit's gain with less to overfit.
WIDEN_K_CATEGORY = 1.35
WIDEN_K_WEEK = 1.17


def _kind(stat: str) -> str:
    """Which model a Yahoo stat name gets."""
    s = stat.lower()
    table = {
        "goals": "G", "assists": "A", "points": "P", "powerplay points": "PPP",
        "power play points": "PPP", "shots on goal": "SOG", "penalty minutes": "PIM",
        "plus/minus": "PM", "wins": "W", "shutouts": "SO", "saves": "SV",
        "goals against": "GA", "goals against average": "GAA", "save percentage": "SVP",
    }
    if s in table:
        return table[s]
    if "average" in s or "percentage" in s or "%" in stat:
        return "RATE?"  # a rate stat we don't model
    return "COUNT"


def supported(stat: str) -> bool:
    """False for rate stats the simulation doesn't model (the caller falls back)."""
    return _kind(stat) != "RATE?"


def _is_goalie(player: dict) -> bool:
    return "G" in (player.get("display_position") or "").split(",")


def simulate_team(
    current: dict[str, float],
    roster: list[dict],
    lastmonth_stats: dict[str, dict],
    games_remaining: dict[str, int],
    stats: list[str],
    *,
    skip_day_to_day: bool = False,
    team_games_lastmonth: dict[str, int] | None = None,
    games_played_week: dict[str, int] | None = None,
    pace: dict[str, dict[str, float]] | None = None,
    lineup: dict | None = None,
    seed: int = SEED,
    n_sims: int = N_SIMS,
) -> np.ndarray:
    """Simulated end-of-week totals, shape (n_sims, len(stats)), columns in `stats`
    order. Unsupported rate stats come back as the banked value in every row.

    `pace` optionally replaces a skater's per-game rates ({player_key: {stat: rate}},
    per game played), e.g. the spec 050 projected pace. Goalies always use last-30.

    Each player draws from his own random stream (seed + player key), so a roster
    change moves only the players swapped: before/after comparisons (add/drop) show
    the swap, not simulation noise.
    """
    S = n_sims
    kinds = [_kind(s) for s in stats]
    col = {k: i for i, k in enumerate(kinds) if k not in ("COUNT", "RATE?")}
    tot = np.zeros((S, len(stats)))
    for i, s in enumerate(stats):
        if kinds[i] not in ("GAA", "SVP"):
            v = current.get(s, 0.0)
            tot[:, i] = 0.0 if v is None or v != v else float(v)
    # goalie aggregates for the rate stats
    ga = np.zeros(S); minutes = np.zeros(S); sa = np.zeros(S); sv = np.zeros(S)
    banked_starts = 0.0
    # Daily lineup fit (spec 051): games each player would be in the lineup for.
    fitted = fit_games(roster, lastmonth_stats, lineup, stats,
                       team_games_lastmonth=team_games_lastmonth, skip_day_to_day=skip_day_to_day,
                       games_remaining=games_remaining)

    for p in roster:
        if is_out(p, skip_day_to_day):
            continue
        lm = lastmonth_stats.get(p["player_key"], {})
        gp = lm.get("games_played", 0) or 0
        if gp <= 0:
            continue
        if fitted is not None:
            n = int(fitted.get(p["player_key"], 0))
        else:
            n = int(games_remaining.get(p.get("team_abbr", ""), 0) or 0)
        rng = np.random.default_rng([seed, zlib.crc32(str(p["player_key"]).encode())])
        if _is_goalie(p):
            share = start_share(p, gp, team_games_lastmonth)
            if games_played_week:
                banked_starts += share * games_played_week.get(p.get("team_abbr", ""), 0)
            if n == 0:
                continue
            _goalie(lm, gp, share, n, stats, kinds, col, tot, (ga, minutes, sa, sv), rng)
        else:
            if n == 0:
                continue
            rates = (pace or {}).get(p["player_key"]) or {s: lm.get(s, 0.0) / gp for s in stats}
            _skater(rates, n, stats, kinds, col, tot, rng)

    # Rate stats: banked rate (weighted by the starts already likely made) + simulated.
    gaa_i, svp_i = col.get("GAA"), col.get("SVP")
    if gaa_i is not None or svp_i is not None:
        b_ga = b_min = b_sa = b_sv = 0.0
        if banked_starts > 0:
            bg = current.get(stats[gaa_i]) if gaa_i is not None else None
            if bg is not None and bg == bg:
                b_ga, b_min = bg * banked_starts, 60.0 * banked_starts
            bs = current.get(stats[svp_i]) if svp_i is not None else None
            if bs is not None and bs == bs:
                b_sa = SHOTS_PER_START * banked_starts
                saves_i = col.get("SV")
                if saves_i is not None and bs > 0 and current.get(stats[saves_i]):
                    b_sa = float(current[stats[saves_i]]) / bs
                b_sv = bs * b_sa
        if gaa_i is not None:
            m = minutes + b_min
            with np.errstate(invalid="ignore", divide="ignore"):
                g = np.where(m > 0, 60.0 * (ga + b_ga) / m, np.nan)
            banked = current.get(stats[gaa_i])
            tot[:, gaa_i] = np.where(m > 0, g, banked if banked is not None else np.nan)
        if svp_i is not None:
            a = sa + b_sa
            with np.errstate(invalid="ignore", divide="ignore"):
                r = np.where(a > 0, (sv + b_sv) / a, np.nan)
            banked = current.get(stats[svp_i])
            tot[:, svp_i] = np.where(a > 0, r, banked if banked is not None else np.nan)
    for i, k in enumerate(kinds):
        if k == "RATE?":
            v = current.get(stats[i])
            tot[:, i] = np.nan if v is None else v
    return tot


def _skater(rates, n, stats, kinds, col, tot, rng):
    S = tot.shape[0]
    rate = {k: max(float(rates.get(stats[i], 0.0) or 0.0), 0.0) for k, i in col.items()}
    pm_rate = float(rates.get(stats[col["PM"]], 0.0) or 0.0) if "PM" in col else 0.0
    G = rng.poisson(rate["G"], (S, n)) if "G" in rate else None
    A = rng.poisson(rate["A"], (S, n)) if "A" in rate else None
    if G is not None and A is not None:
        Pt = G + A
        p_rate = rate["G"] + rate["A"]
    elif "P" in rate:
        Pt = rng.poisson(rate["P"], (S, n))
        p_rate = rate["P"]
    else:
        Pt, p_rate = None, 0.0
    draws = {"G": G, "A": A, "P": Pt}
    if "PPP" in rate:
        if Pt is not None and p_rate > 0:
            draws["PPP"] = rng.binomial(Pt, min(1.0, rate["PPP"] / p_rate))
        else:
            draws["PPP"] = rng.poisson(rate["PPP"], (S, n))
    if "SOG" in rate:
        g_part = G if G is not None else 0
        draws["SOG"] = g_part + rng.poisson(max(rate["SOG"] - rate.get("G", 0.0), 0.0), (S, n))
    if "PIM" in rate:
        lam = rng.gamma(1.0 / PIM_DISPERSION, PIM_DISPERSION * max(rate["PIM"], 1e-9), (S, n))
        draws["PIM"] = rng.poisson(lam)
    if "PM" in col:
        shift = PM_PER_POINT * (Pt - p_rate) if Pt is not None else 0.0
        draws["PM"] = np.round(rng.normal(pm_rate + shift, PM_SD, (S, n)))
    for k, i in col.items():
        if k in ("W", "SO", "SV", "GA", "GAA", "SVP"):
            continue
        d = draws.get(k)
        if d is not None:
            tot[:, i] += d.sum(1)
    # every other counting stat (faceoffs won, hits, blocks, ...): Poisson
    for i, k in enumerate(kinds):
        if k == "COUNT":
            r = max(float(rates.get(stats[i], 0.0) or 0.0), 0.0)
            if r > 0:
                tot[:, i] += rng.poisson(r, (S, n)).sum(1)


def _goalie(lm, gp, share, n, stats, kinds, col, tot, agg, rng):
    S = tot.shape[0]
    ga_agg, min_agg, sa_agg, sv_agg = agg
    per = lambda k: float(lm.get(stats[col[k]], 0.0) or 0.0) / gp if k in col else None
    gaa = float(lm.get(stats[col["GAA"]], 0.0) or 0.0) if "GAA" in col else None
    ga_rate = gaa if gaa else (per("GA") if per("GA") is not None else 2.9)
    sv_rate = per("SV")
    if sv_rate is not None:
        sa_rate = sv_rate + ga_rate
    else:
        sa_rate = SHOTS_PER_START
    w_rate = per("W") if "W" in col else 0.5
    starts = rng.random((S, n)) < share
    GA = rng.poisson(ga_rate, (S, n))
    SA = np.maximum(rng.poisson(sa_rate, (S, n)), GA)
    SVd = SA - GA
    if "SVP" in col and sv_rate is None:
        svp = float(lm.get(stats[col["SVP"]], 0.0) or 0.0)
        if 0 < svp < 1:  # SV% tracked but not saves: shots drawn, saves by his SV%
            SVd = rng.binomial(SA, svp)
            GA = SA - SVd if not gaa else GA
    W = starts & (rng.random((S, n)) < np.clip(w_rate + WIN_PER_GOAL * (ga_rate - GA), 0.02, 0.98))
    GA = GA * starts; SA = SA * starts; SVd = SVd * starts
    if "W" in col:
        tot[:, col["W"]] += W.sum(1)
    if "SO" in col:
        tot[:, col["SO"]] += (W & (GA == 0)).sum(1)
    if "SV" in col:
        tot[:, col["SV"]] += SVd.sum(1)
    if "GA" in col:
        tot[:, col["GA"]] += GA.sum(1)
    ga_agg += GA.sum(1); min_agg += 60.0 * starts.sum(1)
    sa_agg += SA.sum(1); sv_agg += SVd.sum(1)


def outcomes(mine: np.ndarray, theirs: np.ndarray, lower: list[bool]) -> np.ndarray:
    """Per simulated week and category: 1 win, 0.5 tie, 0 loss for me. A side with
    no value (NaN rate stat: no goalie played) loses to one with a value."""
    lo = np.asarray(lower, bool)
    win = np.where(lo, mine < theirs, mine > theirs)
    lose = np.where(lo, mine > theirs, mine < theirs)
    r = np.where(win, 1.0, np.where(lose, 0.0, 0.5))
    na, nb = np.isnan(mine), np.isnan(theirs)
    return np.where(na & ~nb, 0.0, np.where(nb & ~na, 1.0, np.where(na & nb, 0.5, r)))


def _phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _inv_phi(p: float) -> float:
    lo, hi = -8.0, 8.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _phi(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def temperature(days_left: int, week: bool = False) -> float:
    """c for `days_left` (clamped to 1..7)."""
    d = max(1, min(int(days_left), 7))
    return 1.0 + (WIDEN_K_WEEK if week else WIDEN_K_CATEGORY) * (d - 1) / 6


def widen(p: float | None, days_left: int, week: bool = False) -> float | None:
    """Pull a simulated chance toward 50 % by the fitted temperature for `days_left`.
    Once the week is over the result stands. Before that, a sweep of all N_SIMS
    weeks is read as "at least 1 in 2*N_SIMS" from the other side, then widened:
    500 draws can't rule a Monday comeback out."""
    if p is None or days_left <= 0:
        return p
    c = temperature(days_left, week)
    edge = 0.5 / N_SIMS
    p = min(max(p, edge), 1 - edge)
    return _phi(_inv_phi(p) / c)


def chances(
    mine: np.ndarray,
    theirs: np.ndarray,
    stats: list[str],
    lower: frozenset[str],
    days_left: int,
) -> tuple[dict[str, float | None], float]:
    """({stat: chance I win it}, chance I win the week), widened for days left.
    Unsupported rate stats get None; the week chance still counts them, as the
    leader at the banked value."""
    r = outcomes(mine, theirs, [s in lower for s in stats])
    per = {}
    for i, s in enumerate(stats):
        per[s] = widen(float(r[:, i].mean()), days_left) if supported(s) else None
    w, l = (r == 1).sum(1), (r == 0).sum(1)
    week = float(np.where(w > l, 1.0, np.where(w < l, 0.0, 0.5)).mean())
    return per, widen(week, days_left, week=True)


def ranges(sims: np.ndarray, stats: list[str], lo: float = 10, hi: float = 90) -> dict[str, tuple[float, float]]:
    """Each category's likely end-of-week range: the lo-th to hi-th percentile."""
    out = {}
    for i, s in enumerate(stats):
        col = sims[:, i]
        col = col[~np.isnan(col)]
        out[s] = (float(np.percentile(col, lo)), float(np.percentile(col, hi))) if len(col) else (math.nan, math.nan)
    return out
