# 050 — Player trending up / down

## Status
spec (2026-12-05). Not built. Replaces the "Form tag" (HOT / COLD text pill, last-30 vs season
±15 %) that `docs/design-system.md` specifies but never built.

## Why
The Waiver Wire's "Last 30 days" and "Rest of week" numbers can't be told apart from a hot
streak (backlog, 2026-12-02), and on Projection the week is projected from last-30 pace, so a
player on a heater makes the projection look better than it is. A trend mark answers one
question at a glance: **is this player producing differently lately than he did earlier this
season, by more than luck would explain?**

The point is the "more than luck" part. A fourth-liner going from 0.10 to 0.25 goals a game over
eight games is noise; the same jump over fifteen games with shots up too is not. A flat ±15 %
rule flags both, so this spec uses the spread of each stat instead.

## What "trending" means

### Windows
- **Recent** = Yahoo's `type=lastmonth` (last 30 days): totals `X` over `n` games played.
- **Baseline** = the season so far *minus* the last 30 days: totals `B = S − X` over
  `m = N − n` games, where `S`, `N` are season totals and games played. Subtracting keeps the
  two windows independent; comparing last-30 to a season that contains it hides the change.

### Per category (counting stats)
Treat each player-game as a draw with a per-game rate. Under "nothing changed", both windows
share the pooled rate `r = S / N`. The test is the standard two-sample rate comparison:

```
r1 = X / n          recent per game
r0 = B / m          baseline per game
se = sqrt(φ · r · (1/n + 1/m))
z  = (r1 − r0) / se
```

`φ` is a per-category **dispersion factor**: 1.0 is a pure Poisson count, above 1 means the stat
comes in clumps and needs a bigger move before it counts. Starting values (tune later; see
"Later" below):

| Category | φ | Why |
|---|---|---|
| G, A, P, PPP, SHP, GWG, SOG, FW, Saves | 1.0 | Roughly Poisson per game |
| Hits, Blocks | 1.5 | Usage- and opponent-driven, streaky |
| PIM | 3.0 | Comes in 2s, 4s and 5s (fights), so a single game swings it |

A category is **trending up** when `z ≥ 2.0` **and** `r1 ≥ 1.2 · r0`, and **down** when
`z ≤ −2.0` **and** `r1 ≤ 0.8 · r0`. The z bar filters noise; the 20 % bar drops changes that are
real but too small to matter for a pickup. If `r = 0` (never recorded the stat) there is no trend.

### Goalies
- **GAA**: run the test above on goals against (raw `GA`, stat 22, which `_parse_stats` already
  reads for the lastmonth GAA fix) per game played, with the sign flipped, so fewer goals against
  is "up".
- **Saves**: counting stat, as above (it mostly tracks starts and shot volume).
- **SV%**: only if the response carries shots against (stat 24) or saves (25) for both windows;
  then a two-proportion test on saves / shots against. Otherwise no SV% trend.
- **Wins, Shutouts**: never trend. They depend on the team in front of him and are too rare.

### Never trend
**Plus/Minus** (not a count, driven by linemates), **Wins**, **Shutouts**. They still show their
numbers; they just can't produce a mark.

### Player-level mark
The row gets one mark summarising the categories **in view**: the ranked categories on the
Waiver Wire, every category for the player's position type (skater or goalie) on Projection.

```
Z = Σ z_c / sqrt(k + k(k−1)·ρ)     over the k trendable categories in view, ρ = 0.3
```

`ρ` allows for categories moving together (G, A, P, PPP, SOG are correlated), so ten correlated
categories don't add up to a false alarm. The player is **trending up** when `Z ≥ 2.0` *and* at
least one category is trending up on its own (so the mark always has a "because" to show);
down is the mirror. Mixed signals (Z between −2 and 2) show nothing.

With these bars, a player whose true rate never changed gets a mark about 1 time in 20, so a
page of 25 should show about one false mark. Aim for 3–6 marks per page of 25 on real data and
tune the 2.0 / 20 % bars against the demo snapshot and a live week before shipping.

### Minimum data
No mark (for the player or any of his categories) unless:
- skaters: `n ≥ 6` and `m ≥ 10` games;
- goalies: `n ≥ 4` and `m ≥ 8` games played.

This switches trending off for roughly the first six weeks of the season, for call-ups and
rookies whose whole season is the last 30 days, and for players who missed most of the last
month.

## Where it shows

| Place | What | Categories judged |
|---|---|---|
| **Waiver Wire**, Last 30 days and Rest of week | Player mark on the name line; category notches on ranked cells | The ranked (selected) categories |
| **Waiver Wire**, Season | Nothing in v1 (see "Yahoo calls") | — |
| **Add/drop preview** sheet | A "Form" block for the added player | Every category |
| **Projection** player tables (both rosters) | Player mark on the name line | Every category for his position type |
| **Demo** (`/demo/waiver`, `/demo/projection`) | Same as live, from the snapshot | Same |

Leaderboard, H2H, Overview and My season are team-level and get nothing.

## How it looks

Icons, not text: no HOT / COLD pill, no new column.

- **Player mark**: two new line icons in the 16-unit set, `trend-up` (↗) and `trend-down` (↘),
  1.8 stroke, `currentColor`, coloured `--up` / `--down`. 12 px on phone, 13 px on desktop. They
  sit on the name line after the status tag (phone) or after the name and chips (desktop).
  Diagonal on purpose: ▲▼ already mean *rank movement* (Season leaderboard, My season), and the
  two shouldn't be confused.
- **Category notch**: a 5 px right-angle triangle in the cell's top-right corner, `--up` or
  `--down`, on a ranked cell whose category is trending. It sits clear of the Move icon (which
  goes before the number) and of the rank shading. No notch on non-ranked columns.
- **Legend**: the status bar adds `↗ ↘ trending` to its legend only when a mark is on the page,
  in the same mono style as the shading key.
- **Tooltip / label**: the mark's `aria-label` and `title` name the categories, e.g. "Trending
  up last 30 days: SOG, HIT". Desktop shows it on hover; phone relies on the preview sheet.
- **Preview sheet "Form" block** ("show the working"): one mono row per trending category,
  `SOG  3.4 /gm  ← 2.6  ↗`, recent first, baseline after the arrow, then the icon. Up to four
  rows, ups first; "Nothing unusual lately" in `--muted` when there are none. Under it, one
  `--dim` line: "Last 30 days (14 GP) vs earlier this season (22 GP)."
- **Injured players** keep their status tag; the trend mark still shows if the data gates pass
  (a player who was hot before going on IR is useful to know about), but never instead of the
  status tag.

The design-system "Form tag" row is replaced by a "Trend mark" row describing the above, and the
two icons join the `icon()` macro.

## Data and Yahoo call cost

| Input | Waiver (Last 30, Rest of week) | Projection |
|---|---|---|
| Last-30 totals + GP | Already fetched and cached (lastmonth cache) | Already fetched (`get_players_lastmonth_stats`) |
| Season totals | Already in the season pool call | **Not fetched today** |
| Season GP (stat 0) | In the same response, just not parsed: parse it (`include_games_played=True`) | **Not fetched today** |
| Raw GA (stat 22) both windows | Parsed for lastmonth; parse for season too | Same |

- **Waiver Wire: zero new Yahoo calls.** Everything is already in responses we fetch; we only
  parse one more field. The cached season pool gains a `games_played` column (additive; a pool
  cached before the change has no column, so rows show no mark until the 24-hour refresh).
- **Projection: needs season stats for both rosters.** Preferred: ask for them inside the roster
  call we already make (`/team/{key}/roster;week=N/players/stats`), which Yahoo documents as
  returning season stats per player, so **zero new calls**. Not yet checked against a live
  response; check on Carlin's Mac before building. Fallback: one `/players;player_keys=…/stats`
  batch per 25 players (2 calls for two rosters), cached 24 h per player key like lastmonth.
- **Waiver Wire, Season period**: lastmonth isn't loaded in this view, so marks would cost one
  extra batch call per page (cached 24 h, shared with the Last 30 cache). Left out of v1.
- No NHL schedule or game-log calls. Everything comes from totals.

## Code shape

- `analysis/trend.py` (new, framework-free): `category_trends(recent, season, categories)` →
  `{category: {"z", "r1", "r0", "dir"}}` and `player_trend(cat_trends, in_view)` →
  `{"dir": "up" | "down" | None, "because": [...]}`. Pure functions on dicts; φ and the bars as
  module constants.
- `data/players.py`: season parse keeps `games_played` and raw GA.
- `data/demo.py`: `players_season.parquet` gains `games_played` (and GA for goalies);
  Projection's demo pair data gains season totals per rostered player. Edge-case script adds one
  clear riser, one clear faller, one noisy "big % change on few games" player who must **not**
  get a mark, an IR player with a mark, and a call-up with no baseline.
- Waiver and Projection routes compute trends on one shared path for live and demo (rule 4).

## Edge cases
- **Few games** either window: no mark (gates above).
- **Injured / returning**: a player back from injury has few last-30 games, so the gate usually
  hides the mark; that's intended.
- **Traded or new line**: shows as a trend if it changed production, which is the point.
- **Baseline of zero** (a defenceman with 0 PPP, then 3 in 12 games): the pooled rate is above
  zero, so z is defined; the 20 % bar passes; the z bar decides.
- **Stale cache mismatch**: season and lastmonth caches refresh separately, so `S − X` or
  `N − n` can come out negative for a day. Clip to zero; if `m` falls under the gate, no mark.
- **Goalie GP vs starts**: GP counts relief appearances. Accepted for v1.
- **Off-season / empty lastmonth**: no data, no marks, no errors.

## Acceptance criteria
- [ ] `analysis/trend.py` with tests in `tests/test_trend.py` on hand-built totals: clear up,
      clear down, big % change on few games (no mark), zero baseline, below each gate, PIM's
      higher φ needing a bigger move, GAA sign flip, +/- / W / SHO never trending, mixed signals
      giving no player mark.
- [ ] Waiver Wire (Last 30, Rest of week) shows the player mark and cell notches, live and demo,
      with no new Yahoo calls (test asserts the call count is unchanged).
- [ ] Projection rosters show the player mark, live and demo, using the call plan agreed above.
- [ ] Add/drop preview shows the Form block.
- [ ] Legend appears only when a mark is on the page. Checked in a browser on phone and desktop,
      light and dark, including `/demo/*`.
- [ ] `docs/design-system.md` "Form tag" row replaced; `docs/DECISIONS.md` records the test and
      thresholds; `docs/LEARNINGS.md` notes the roster-with-stats finding.

## Out of scope
- Using trend in rankings or projections (e.g. blending recent and season rates). Display only.
  The backlog's variance-aware projections can build on `analysis/trend.py` later.
- Per-game logs, multi-season baselines, notifications ("X is heating up").
- Team-level trends (My season already covers that).

## Later
- When the per-player variance backlog item fetches game logs, replace the fixed φ with each
  category's measured dispersion (and optionally each player's own).
- Optional "last 7 days" window (`type=lastweek`) as a second, shorter recent window.

## Open questions for Carlin
1. Projection season stats: OK to add up to 2 cached calls if the roster call can't carry them?
2. Waiver Wire Season view: worth one extra cached call per page to show marks there too?
3. Cell notches: keep, or player mark only (less on screen)?
