# 050 — Player outlook: projected pace and running hot / cold marks

## Status
spec, revised 2026-12-05 after two backtests. Not built. Replaces the first version of this spec
(a z-test of last 30 days against the season before them) and the "Form tag" (HOT / COLD pill,
last-30 vs season ±15 %) in `docs/design-system.md`, which was never built.

Evidence: write-up "Does the trending mark predict the next few weeks?"
(https://claude.ai/artifact/1mmqWoKkXw7LQx3Xq9rNf6). Scripts and results are in the project
files under `analysis/trending-backtest/`.

## Why
Two questions, one answer:

1. **Is this player running above or below his usual level?** (the ↘ ↗ marks)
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

## The marks: running hot ↘ / running cold ↗

The marks answer "is he running above or below his usual level?", using the projected pace:

```
diff = (projected − season_pace) / season_pace
```

- **↘ running hot** (any trendable category): `diff ≤ −15 %`. His numbers are above his usual
  level, so expect fewer. Sell high, or don't chase him.
- **↗ running cold** (**Shots and Hits only**): `diff ≥ +15 %`. His numbers are below his usual
  level, so expect more.
- Only for players whose season pace in that category is in the top half of the pool on screen
  (or of the two rosters on Projection). A depth player going from 0.05 to 0.07 goals a game is
  not news.
- **Player-level mark**: ↘ on the name line when at least two categories in view are ↘ and none
  are ↗. No player-level ↗: it would rest on two categories only.

Why ↘ everywhere but ↗ only for two stats (backtest, one week ahead, top-half producers):

| Category | ↘ marked: did worse than season pace | Unmarked: did worse | ↗ marked: did better | Unmarked: did better |
|---|---|---|---|---|
| Faceoffs won | 79 % | 55 % | 46 % | 45 % |
| PIM | 74 % | 63 % | 46 % | 36 % |
| Shots | 69 % | 56 % | **77 %** (about 30 cases) | 43 % |
| Blocks | 69 % | 56 % | 52 % | 43 % |
| Power-play points | 69 % | 65 % | 35 % | 35 % |
| Points | 68 % | 56 % | 53 % | 43 % |
| Assists | 67 % | 58 % | 53 % | 41 % |
| Goals | 67 % | 58 % | 51 % | 41 % |
| Hits | 66 % | 54 % | **59 %** | 45 % |

↘ beats the unmarked rate in every stat (and rises to 68–79 % over three weeks). ↗ is right about
half the time in most stats, little better than unmarked players; its average size (+26 %) comes
from a few very big weeks. Shots and Hits are the exceptions. Revisit ↗ for other stats when more
seasons are tested.

This is not "hot lately" in the sense of a real change in skill or role. That is a separate
backlog item ("catch players going hot or cold for real", `docs/TODO.md`). The tooltip says it
plainly: "Running hot: projected below his season pace (G, P)".

The previous z-test rule (last 30 vs earlier season) scored +13 % / −16 % on average size, with
weaker cases in G, A and P and a backwards PIM signal. It is dropped.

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

- **Marks**: two new line icons in the 16-unit set, `trend-down` ↘ (running hot) and `trend-up` ↗ (running cold, Shots and Hits only),
  1.8 stroke, `--up` / `--down`, 12 px phone / 13 px desktop, on the name line after the status
  tag. Diagonal so they aren't read as ▲▼ rank movement.
- **Cell mark**: a 5 px triangle in the top-right corner of a ranked cell, `--up` or `--down`.
  Clear of the Move icon (before the number) and the shading.
- **Legend**: the status bar adds `↘ running hot` (and `↗ running cold` when one shows) only when a mark is on the page.
- **Outlook block** in the preview sheet ("show the working"): one mono row per marked category,
  `G  season 0.40 → projected 0.27 /gm  ↘`, then one `--dim` line: "Projected from this season,
  the last 30 days and last season."
- **Injured players** keep their status tag; the mark can still show next to it.

The design-system "Form tag" row becomes "Running hot / cold mark", and the two icons join `icon()`.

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
  adds a cold shooter (↗ on Shots), a hot scorer (↘), a rookie with no last season, and a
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
      per category, rookie fallback, top-half gate, ±15 % bars, ↗ only for Shots and Hits, player-level ↘ rule,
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

## Decided with Carlin (2026-12-05)
- Go ahead with the recipe; Rest of week and Projection switch from last-30 pace to projected pace.
- ↘ "running hot" for every trendable stat, ↗ "running cold" only for Shots and Hits.
- Real hot/cold (skill or role change) detection is a separate backlog item.

## Answered at build time (2026-12-05)
- Last-season call approved; Carlin: cache it for good, not 24 h (last season never changes).
- Built with both cell marks and the player mark (recommended option, shown on the card).

## Open questions for Carlin
1. OK to add the last-season call (one per 25 new players, cached all season) and its cache type?
   Ask again at build time, after the live check of `season=`.
2. Cell marks and player mark, or player mark only?
