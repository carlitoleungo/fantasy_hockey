# 050 — Player outlook: projected pace and ↗ ↘ marks

## Status
spec, revised 2026-12-05 after two backtests. Not built. Replaces the first version of this spec
(a z-test of last 30 days against the season before them) and the "Form tag" (HOT / COLD pill,
last-30 vs season ±15 %) in `docs/design-system.md`, which was never built.

Evidence: write-up "Does the trending mark predict the next few weeks?"
(https://claude.ai/artifact/1mmqWoKkXw7LQx3Xq9rNf6). Scripts and results are in the project
files under `analysis/trending-backtest/`.

## Why
Two questions, one answer:

1. **Is this player going to do better or worse than his numbers say?** (the ↗ ↘ mark)
2. **What pace should the week projection use?** Rest of week and Projection use last-30 pace
   today.

We replayed eleven ways of predicting a skater's next 1–3 weeks over two NHL seasons (2023-24,
2024-25, about 47,000 player-games each), every week from week 6 on, for nine categories:

| Method | Next 7 days | Next 21 days |
|---|---|---|
| Last 14 days | −43 % | −100 % |
| **Last 30 days (what the app uses)** | **−13 %** | **−31 %** |
| Weighted recent form, half-life 5 / 10 / 20 games | −7 / −1 / +0.5 % | −19 / −4 / 0 % |
| Ice-time based (season output per minute × recent minutes) | +0.3 % | +0.3 % |
| Shooting % regression (goals only) | +1.8 % | +4.3 % |
| Season pace, shrunk toward position average | +2.0 % | +4.5 % |
| **Season pace (baseline)** | 0 | 0 |
| Season pace, shrunk toward last season | +3.5 % | +8.0 % |
| **Recipe below (season + a little last-30, shrunk toward last season)** | **+4.6 %** | **+9.3 %** |
| Combined regression on all of the above | +5.2 % | +9.9 % |

The table shows how much less error each method has than season pace (+ is better). Error is
squared miss per game, scaled per category and averaged across categories. Parameters were fitted
on one season and tested on the other.

What this says:
- **Recent form alone loses.** Any window shorter than the season is noisier than it is
  informative, except for faceoffs won and hits, where role changes show up fast.
- **Last season is the strongest single addition.** A player's established level pulls his
  season-to-date pace back toward where it belongs. Most "trends" in goals and points are luck.
- **Ice time and shooting % add little on top.** The combined model beats the recipe by only
  0.6 points and needs per-game data Yahoo doesn't give us cheaply. Not worth the complexity.

## The recipe: projected pace

Per player, per category:

```
base      = w · last30_pace + (1 − w) · season_pace
prior     = (last_season_total + 20 · position_avg) / (last_season_GP + 20)
projected = (base · season_GP + k · prior) / (season_GP + k)
```

- `position_avg` = this season's league-wide per-game rate for forwards or defencemen (from the
  player pool already in the cache; the demo snapshot carries a fixed table).
- A player with no last season (rookie, back from Europe) gets `prior = position_avg`.
- `w` and `k` per category, rounded from the fits (both seasons agreed within one grid step):

| Category | w (last-30 weight) | k (games of last season) | Note |
|---|---|---|---|
| G | 0 | 60 | Goal streaks are luck; lean on last season |
| A | 0.10 | 40 | |
| P | 0.15 | 30 | |
| PPP | 0.25 | 40 | PP role shows in recent games |
| SOG | 0.20 | 15 | Stabilises fast |
| FW | 0.40 | 5 | Role-driven; recent counts most |
| HIT | 0.25 | 10 | |
| BLK | 0.15 | 30 | |
| PIM | 0.05 | 80 | Almost all noise |
| Other skater counts (SHP, GWG, …) | 0.10 | 40 | Untested; use the A row |

These constants live in `analysis/outlook.py` as one table. With fixed constants the recipe scores
+4.6 % (7 days) and +9.5 % (21 days), the same as fitted.

**Not tested: goalies, +/-, Wins, Shutouts.** Goalies keep season pace for now; +/-, Wins and
Shutouts never get a mark.

## The ↗ ↘ mark ("outlook")

The mark answers "will he do better or worse than his season numbers?", using the projected pace:

```
diff = (projected − season_pace) / season_pace
```

- A **category** is ↗ when `diff ≥ +15 %` and ↘ when `diff ≤ −15 %`.
- Only for players whose season pace in that category is in the top half of the pool on screen
  (or of the two rosters on Projection). A depth player going from 0.05 to 0.07 goals a game is
  not news.
- Backtest at 15 %, next 3 weeks, top-half producers: ↗ categories produced **+26 %** over season
  pace and ↘ categories **−28 %**. Unmarked ones came in at −2 %. That is about 0.6 ↗ and 0.9 ↘
  category marks per player per week, so cells carry the detail and the player-level mark has to
  summarise.
- **Player-level mark**: ↗ when at least two of the categories in view are ↗ and none are ↘;
  ↘ the other way round. Mixed shows nothing. Backtest over all nine categories: about 6 % of
  players get ↗ and 14 % ↘ (roughly 1–2 and 3–4 on a page of 25). Over the next 3 weeks, 57 % of
  ↗ players beat their season pace, against 47 % unmarked and 35 % ↘.

This is a different signal from "hot lately". Most ↘ marks will be players running above their
usual level (sell high), and many ↗ marks players running below it (buy low). Only for FW, HIT
and PPP does recent form drive it. The tooltip says so plainly: "Projected above his season pace
(SOG, PPP)".

The previous z-test rule (last 30 vs earlier season) scored +13 % / −16 % on the same question with
weaker cases in G, A and P, and a backwards PIM signal. It is dropped.

## Where it shows

| Place | What changes |
|---|---|
| **Projection** (both rosters) | Rest-of-week numbers use projected pace instead of last-30 pace. Player mark on the name line. |
| **Waiver Wire, Rest of week** | Values use projected pace. Player mark and cell marks. |
| **Waiver Wire, Last 30 days** | Values stay last-30 (the period label says so). Player mark and cell marks, so a hot number that won't last is flagged. |
| **Waiver Wire, Season** | Values stay season. Marks use `w = 0` (no last-30 needed), so no extra call. |
| **Add/drop preview** | Week chance uses projected pace; an "Outlook" block shows the working. |
| **Move icons, win chance** | Follow from the projected totals; no separate change. |
| Demo pages | Same, from the snapshot. |

Leaderboard, H2H, Overview and My season are team-level and don't change.

## How it looks

Icons, not text: no pill, no new column.

- **Player mark**: two new line icons in the 16-unit set, `trend-up` ↗ and `trend-down` ↘,
  1.8 stroke, `--up` / `--down`, 12 px phone / 13 px desktop, on the name line after the status
  tag. Diagonal so they aren't read as ▲▼ rank movement.
- **Cell mark**: a 5 px triangle in the top-right corner of a ranked cell, `--up` or `--down`.
  Clear of the Move icon (before the number) and the shading.
- **Legend**: the status bar adds `↗ ↘ outlook` only when a mark is on the page.
- **Outlook block** in the preview sheet ("show the working"): one mono row per marked category,
  `SOG  season 2.6 → projected 3.1 /gm  ↗`, then one `--dim` line: "Projected from this season,
  the last 30 days and last season."
- **Injured players** keep their status tag; the mark can still show next to it.

The design-system "Form tag" row becomes "Outlook mark", and the two icons join `icon()`.

## Data and Yahoo call cost

| Input | Have it today? | Cost |
|---|---|---|
| Season totals | Waiver: in the pool call. Projection: no. | See below |
| Season GP (stat 0) | In the same responses, not parsed | Parse it; free |
| Last-30 totals + GP | Waiver (Last 30, Rest of week), Projection | Already fetched |
| **Last season totals + GP** | No | New: `/players;player_keys=…/stats;type=season;season={last}` in batches of 25 |
| Position averages | Derivable from the cached pool | Free |

- **Last season** never changes, so cache it per player key for the rest of the season (new cache
  type, e.g. `prev_season`). Cost: one call per 25 players the app has never seen, then nothing.
  A page of 25 new waiver players is one call; both rosters are two calls the first time.
  **Owner check needed (new Yahoo calls + new cache type).** Not yet checked against a live
  response that `season={year}` works for player stats; check on Carlin's Mac first.
- **Projection season totals** for rostered players: preferred via the roster call
  (`/team/{key}/roster;week=N/players/stats`), zero new calls; fallback one batch per 25 players,
  cached 24 h. Needs the same live check.
- No game logs, no NHL API calls, no per-player loops.

## Code shape

- `analysis/outlook.py` (new, framework-free): `projected_pace(season, last30, prev, pos_avg,
  category)` and `outlook(projected, season, in_view, top_half)` returning
  `{"dir": "up" | "down" | None, "cats": {...}}`. Constants table at the top.
- `analysis/projection.py`: take a per-player pace dict instead of reading last-30 directly, so
  live, demo and the preview all use `projected_pace`.
- `data/players.py`: parse season GP; add `get_players_prev_season_stats(...)` (batched, like
  lastmonth).
- `data/cache.py`: `prev_season` type keyed by player key, no expiry within a season.
- `data/demo.py` + snapshot: add `players_prev_season.parquet` and season GP. Edge-case script
  adds a buy-low player (↗), a sell-high player (↘), a rookie with no last season, and a
  depth player whose big % change must not get a mark.

## Edge cases
- **Rookies / no last season**: prior = position average.
- **Traded or new role**: shows through the last-30 weight in FW, HIT, PPP, SOG; slower elsewhere,
  by design.
- **Early season** (few games): the prior dominates, which is what you want; marks still need the
  top-half rule, so they stay sparse.
- **Season pace of 0** in a category: no mark (diff undefined).
- **Injured / returning**: last-30 may be tiny; with small `w` it barely matters.
- **Off-season / empty lastmonth**: `w` term drops to season pace.

## Acceptance criteria
- [ ] `analysis/outlook.py` with `tests/test_outlook.py` on hand-built numbers: recipe arithmetic
      per category, rookie fallback, top-half gate, ±15 % bars, player-level two-category rule,
      mixed signals giving no mark, +/- / W / SHO never marked.
- [ ] Projection and Waiver Rest of week use projected pace, live and demo, through one shared
      path. Existing projection tests updated for the new pace.
- [ ] Marks on Waiver (all three periods) and Projection, live and demo.
- [ ] Yahoo call count: unchanged on repeat visits; at most one extra call per 25 unseen players.
- [ ] Checked in a browser on phone and desktop, light and dark, including `/demo/*`.
- [ ] `docs/design-system.md` row replaced; `docs/DECISIONS.md` records the recipe, the
      backtest and why last-30 pace was dropped; `docs/LEARNINGS.md` notes the `season=` finding.

## Out of scope
- Goalie projections (keep season pace; test later).
- Ice-time and shooting-% models, game logs, multi-season history beyond one prior season.
- Ranking the Waiver Wire on projected pace (TODO "Rank waivers on projected stats" can build on
  `projected_pace` later).

## Open questions for Carlin
1. OK to add the last-season call (one per 25 new players, cached all season) and its cache type?
2. Rest of week and Projection switch from last-30 pace to projected pace. That changes numbers
   you're used to. OK?
3. Cell marks and player mark, or player mark only?
