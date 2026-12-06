# Decisions

The choices currently in force, one line each with the reason. The full reasoning (options
considered, "revisit if" triggers) is in `docs/archive/decisions-history.md`, under the same
titles; superseded entries are in `docs/archive/decisions-superseded.md`.

When you make a new architectural choice, add a line here (newest at the top of its section)
and, if it needs more than a few sentences, a full entry in the history file.

## Stack and runtime

- **FastAPI + Jinja2 + HTMX + Alpine + Tailwind via CDN, no JS build** (2026-04-10). The UI is
  tables and filters, so a Python-only stack keeps `data/` and `analysis/` directly importable.
- **Responsive web only; no native app or PWA for now** (2026-04-10).
- **Hosting: Vercel (Python runtime) + Supabase Postgres, at hockey.carlinleung.com** (owner,
  2026-12-05; replaces "single uvicorn worker on one pinned Fly machine with a volume", which
  was never deployed). Carlin already runs a Vercel + Supabase app and chose one familiar,
  free setup over Fly's run-as-is simplicity, accepting the rework. Vercel keeps no disk and
  runs several copies at once, so with `DATABASE_URL` set sessions and the Yahoo cache live in
  Postgres (`db/postgres.py`); without it (local runs, tests) the app uses SQLite and parquet
  files exactly as before. Both regions are US East (Vercel `iad1`, Supabase `us-east-1`).

- **Dependencies are locked** (owner, 2026-12-02; moved to `pyproject.toml` 2026-12-05).
  `pyproject.toml` pins the direct dependencies (and holds transitive versions to the tested
  ones via `constraint-dependencies`); `uv.lock` is the full lock, which Vercel installs;
  `requirements-web.txt` is exported from it for the Dockerfile and local venvs;
  `requirements-dev.txt` adds pinned pytest and httpx. A deploy can no longer pick up a newer
  pandas or fastparquet than the tests ran on. Python is 3.12 (Vercel's default).

## Auth and sessions

- **Server-side sessions: tokens in the database, opaque `session_id` cookie (30 days)**
  (2026-04-10; Postgres in production since 2026-12-05). Tokens never leave the server. The
  tables have row level security on with no policies, so Supabase's public API can't read
  them; the app connects as the database owner.
- **OAuth is hand-rolled with `requests` in `auth/oauth.py`; `yahoo_oauth` is not used**
  (2026-03-03). That library only supports an interactive terminal flow.
- **`optional_user` for pages that serve both logged-in and logged-out visitors** (2026-05-30);
  `require_user` for protected pages.

## Cache

- **The parquet cache stays keyed by league, not user** (2026-07-23). It holds no user-private
  data, and per-user keys would multiply Yahoo calls. Locally, writes use temp-file +
  `os.replace()` and read-modify-write paths take a per-league `threading.Lock`.
- **Parquet goes through fastparquet, not pyarrow** (2026-12-06, Carlin's OK, cold starts).
  `data/parquet.py` is the one place that reads and writes it. Same file format, so no
  migration; pyarrow was ~150 MB of the bundle.
- **In production the cache is a Postgres table behind a pluggable store** (2026-12-05).
  `data/cache.py` keeps the parquet format, keys and staleness rules and stays DB-free;
  `db/postgres.py` `PostgresCacheStore` stores the parquet bytes per (scope, data_type) in
  `cache_entries`, and `web/main.py` plugs it in when `DATABASE_URL` is set. Read-modify-write
  takes a transaction-scoped advisory lock per entry, which serialises it across copies of the
  app. Each copy remembers the last bytes it read and only re-downloads an entry whose
  `updated_at` has moved. Postgres over Supabase Storage: one service, one connection, and
  the lock comes free. In-process memos (stat categories, week dates, the Moves week
  projection, my-team keys) stay per copy: a cold start or a second copy refetches them.
- **League-independent data is shared across leagues** (2026-07-23 plan, built 2026-12-02 on
  the owner's go-ahead). Last-30-day player stats live in `CACHE_DIR/_shared/` as
  `ww_lastmonth__<scope>.parquet`, one file per scoring-category set (`cache.lastmonth_scope`),
  so leagues with the same categories share one file. The NHL schedule is a 10-minute
  in-process memo shared by every league. Season pools stay per league: "available" depends on
  the league's rosters.
- **Matchups: the current week is always re-fetched; earlier weeks are delta-fetched using
  `max(week)` in the cached data** (2026-05-31, 2026-03-03). The previous week is re-fetched
  once per calendar day (marker `matchups_refetch_week_{n}` in `last_updated.json`) to pick up
  its last games and stat corrections (2026-12-02). Fragment swaps (week or team change) read
  the cache with `get_cached_matchups()` and make no Yahoo call (2026-12-02).

## Yahoo API usage

- **Prefer collection endpoints**: one `/league/{key}/teams/stats;type=week;week={w}` call for
  all teams (2026-03-23); per-stat bulk fetches for waiver and projection, never per-player
  (2026-05-30).
- **`type=lastmonth` is the only param that returns last-30-day player stats** (2026-03-23).
  Available players take 2 calls per page of 25 (season list, then batch lastmonth).
- **`_as_list()` and `_coerce()` in `data/client.py` are the shared fixes for xmltodict
  single-item lists and `'-'`/`None` stat values** (2026-03-03, 2026-03-23).
- **Unknown and display-only stats are silently skipped** (2026-03-03).
- **Leagues are filtered on `game_code == "nhl"`, not the game name** (2026-03-03).
- **League names for the nav come from a process-wide memo in `data/leagues.py`**, filled by
  the league picker, with one `/league/{key}` call on a miss (2026-12-02). Previously every
  page re-listed all the user's leagues (2+ calls) to find one name.
- **The user's own team comes from `/users;use_login=1/games;game_codes=nhl/teams`, fetched
  once per session and kept in memory** (`web/routes/common.my_team_key`, 2026-12-02). Not
  stored in SQLite so the session schema stays unchanged; a restart costs one call per active
  session. Pages match it by team name via the matchups frame.
- **Stat categories are memoised in process for a day; weeks are never cached** (2026-12-02,
  option A of spec 046 without the disk tier). `current_week` stays live per 2026-05-31.
- **One `/settings` call per page**: `get_settings_and_categories()` when both the weeks and
  the categories are needed, and pass the categories down instead of re-fetching
  (2026-12-02).
- **The weekly totals count as fresh for 3 minutes after a refresh** (`data/matchups.py`
  `FRESH_SECONDS`, 2026-12-06, page speed). Within that window `get_matchups()` reads the
  cache and skips both Yahoo calls (`/settings` and this week's totals), so moving between
  pages doesn't wait on Yahoo. The check is the cache entry's `updated_at`, shared by every
  copy of the app. `current_week` can be up to 3 minutes late at a week's rollover.
- **Independent Yahoo calls in one request run side by side** (2026-12-06, page speed). The
  Projection inputs run in rounds (settings and teams, then this week's scoreboard, totals and
  your roster, then the opponent's roster and the NHL schedule, then the player stats); the
  Waiver pool fetches its (position, stat) pools at once. Same calls as before, at most 4 at
  a time; the request waits for the slowest call of a round, not their sum.

## Web layer

- **Motion is CSS plus one small hand-written `web/static/motion.js`, no animation library**
  (2026-12-05). It loads un-deferred at the end of `<body>` so first-load classes land before
  the first paint, and does nothing under `prefers-reduced-motion`. See design-system "Motion".

- **Feature pages are a full-page shell plus HTMX fragments** (2026-05-30); shared route helpers
  live in `web/routes/common.py` (2026-05-30).
- **Live and demo handlers share one compute/render helper** so they cannot drift (2026-07-03);
  `web/routes/projection.py` `_render_matchup` is the reference. Every authenticated feature
  route needs a `/demo/*` counterpart, or a TODO entry if it is deferred (2026-05-30).
- **The nav comes from one shared shell-context helper; pages that can't resolve the user
  (error pages) render nav-free, and exception handlers never derive auth** (2026-07-03,
  2026-07-25).
- **Rank-to-colour mapping lives in templates, not `analysis/`** (2026-04-19). `analysis/`
  may return shade *levels* (0–4, `shade_levels`); templates map them to classes (2026-11-05).
- **Waiver Wire shows games remaining in every period, and the current week's dates are kept
  in memory per league for the day** (2026-11-08, owner's call). One scoreboard call per league
  per day instead of one per filter change; safe because of the single worker. The "Rest of
  week" period projects last-30 per-game pace × games left (`project_rest_of_week`), the same
  maths as the Projection page, from data Last 30 days already fetches.
- **Off-nights: fewer than half the NHL's teams play that night, judged on the full week's
  slate (finished games included); the Waiver Wire OFF column counts each player's
  remaining games on those nights** (2026-07-23 rule, built 2026-12-02 from specs 047 to 049).
  One NHL schedule fetch (`get_week_slates`) feeds both GR and OFF; display only, not a ranking
  input. OFF shows in every period, like GR (the spec predates GR showing in Season).
- **Projection: injured (IR, OUT, NA, SUSP) players count 0; day-to-day (DTD, GTD) players
  have a toggle, "Count them" (default) or "Leave out", applied to both teams at once**
  (owner, 2026-12-02). Both outcomes render server-side and Alpine switches them, so the
  toggle costs no Yahoo calls.
- **The visual design system is `docs/design-system.md`** (2026-11-05). Tailwind is a built
  stylesheet, not the CDN: sources in `web/styles/`, output committed to `web/static/app.css`
  so the Docker image needs no Node. Fonts are self-hosted from `web/static/fonts/` (no Google
  Fonts call). Redesigned pages follow the system light/dark setting; pages not yet redesigned
  pin light via `base.html`'s `theme_attr` block, because their gray utility classes are
  unreadable on dark tokens.
- **Cardboard reskin: retro hockey-card look over the same layout** (owner, 2026-12-04). Cream
  and navy light theme, warm umber "cardboard" dark theme with a sage accent, Bricolage
  Grotesque + DM Mono (replacing IBM Plex and Barlow Condensed, so the `@fontsource` dev
  dependencies changed), card frames, EN/FR name bars and totals lines. Chosen from five blends
  and five dark palettes; shipped before the UX-audit changes so those land on the final look.
  The `cond` font role keeps its name to avoid template churn. The "Did you know?" fact box from
  the mockups is left to the UX review. The French titles on the name bars were dropped on
  2026-12-04 (owner: less text on screen).
- **htmx and Alpine are vendored, not loaded from CDNs** (2026-11-14): pinned copies in
  `web/static/vendor/` with the version in the filename (htmx 2.0.4, Alpine 3.17.5), licences
  alongside. Same reasoning as the fonts and Tailwind: no third-party calls at page load, exact
  versions, and headless browsers without internet access can click-test the app. To upgrade,
  replace the file, rename it with the new version and update `base.html`.
- **The phone Leaderboard uses the Waiver Wire's two-line layout, not a sideways-scrolling
  table** (2026-11-15). The 2026-11-05 mockup showed a pinned team column with "swipe for
  more", but the owner later rejected sideways scrolling on the phone Waiver Wire because the
  stats are the point of the screen, so the Leaderboard follows suit: team line, then every
  category on one shaded line (`.pg-xtight` drops numbers to 10 px at 13+ categories).
- **The selected league is stored in the session (`user_sessions.league_key`); routes stay
  bare (`/overview`, `/waiver`, `/projection`)** (2026-04-19).
- **Selecting a league goes straight to the Leaderboard** (2026-12-02). `POST /leagues/select`
  redirects to `/overview` rather than back to the picker: picking is a means to an end, and
  the app bar's league chip (signed in only) is the way back to switch.
- **The landing page previews real demo data, not a picture** (2026-12-02).
  `web.routes.home.landing_preview()` ranks the demo last-30 pool on G + A + PPP and is
  memoised (the snapshot is static), so logged-out visits cost no Yahoo calls.
- **The app is installable (PWA) with a manifest and icons** (Carlin, 2026-12-06). Chrome no
  longer needs a service worker to offer "Install". The data is live, so nothing that holds
  data is ever cached: no offline mode, no cached pages (a cached HTML page could also outlive
  a Vercel deploy).
- **A service worker shows a launch screen during cold starts, and does nothing else**
  (Carlin asked for a loading page on launch, 2026-12-06). A manifest splash only covers the
  browser starting, not Vercel waking the function, and static files come from the function
  too, so only a worker can paint something before the server answers. `web/static/sw.js`
  caches just `launch.html`, the 192 px icon and one font. On a launch (no app window open)
  it sends the page request as usual; if no answer comes within 450 ms it shows the launch
  screen, which at once asks for the page again, and the worker answers that with the first
  request still in flight, so the server renders once. In-app navigation, `/auth/*`, non-GET
  and non-page requests pass straight through. No navigation preload: the browser would send
  the launch screen's repeat request to the server as well. Served at `/sw.js` (root scope,
  `no-cache`) with a cache name hashed from the files it caches. Manifest: `web/static/manifest.webmanifest`, `start_url` `/`
  (signed in = league picker, signed out = landing). Icons in `web/static/icons/` are rendered
  from `scripts/app-icon/icon.html` by `node scripts/app-icon/render.js <option>` (dev-only,
  needs Playwright); `/favicon.ico` is served from the root for browsers that ask for it.
  The icon is an all-play column: lost, tied, won chips (Carlin, 2026-12-06, option T4): sport-neutral, because the app may
  grow to cover other fantasy sports.

## Analysis

- **The Waiver Wire opens ranked on your weak categories, Rest of week** (owner, 2026-12-05;
  declutter audit D6). Weak = bottom third over the completed weeks, from cached weekly
  totals. Owner accepted that this loads the table (and its Yahoo calls on a cold cache)
  on every plain visit, instead of an empty page waiting for a pick.
- **Phones navigate with a bottom tab bar, not a hamburger menu** (owner, 2026-12-06;
  declutter audit D1). The three pages sit at the thumb and are always one tap away, which
  suits the installed app (PR #45). Desktop keeps the top nav.
- **Head-to-Head is a sheet on the Overview, not a page** (owner, 2026-12-05; declutter audit
  D2). Every leaderboard row opens it, so comparing starts from the team you're looking at.
  It keeps every option the page had: both teams, quick ranges (Season / Last 4 / This
  week) and any week from / to. `/overview/head-to-head` and the demo URL redirect to the
  Overview so old links still land somewhere.
- **Ties rank with `method='min'` (both tied teams get the better rank)** (2026-03-03).
- **`LOWER_IS_BETTER` lists both full stat names and abbreviations** (2026-03-03).
- **Leaderboard shading is by league position, not percentile** (2026-11-15).
  `team_scores.rank_shade_levels`: the column leader(s) get `s4`, everyone else is placed by
  `(rank - 1) / (teams - 1)` using the *average* rank of a tied group, and a column where
  every team is tied gets no shade. A percentile cut (as on the Waiver Wire, which ranks a pool
  of hundreds) would leave the leader of an 8-team league un-bolded, and `min` ranks would
  shade nine teams tied on 0 shutouts as if they were near the top.

- **Season leaderboard = ranks of mean weekly totals over completed weeks** (2026-12-04,
  `analysis/season.py`). The latest week in the matchups cache is always the in-progress one,
  so it is left out of season means, movement and all-play. Movement (▲▼) compares a team's
  position with and without the latest completed week. These are our rankings on Yahoo's
  weekly totals, not Yahoo's standings: standings are W-L against scheduled opponents, so the
  two differ by schedule luck. All-play (every team against every team, every week) is shown
  beside them for the same reason. No extra Yahoo calls: all of it comes from cached matchups.
- **Overview opens on Season, with a Week toggle** (2026-12-04). The You card (percentile per
  category, all-play record by week) sits above the season table and answers "how am I doing
  against the league?"; the week table and stepper move to `?view=week`.

- **Win chance = Phi(projected margin / (sqrt 2 x weekly swing x sqrt(days left / 7)))**
  (2026-12-04, `analysis/win_chance.py`). Weekly swing is the league's pooled SD of weekly
  totals around each team's own mean, over completed weeks, from the cached matchups (no
  Yahoo call; without a cache the page shows no chances). The week chance treats categories
  as independent and takes the normal approximation to winning more categories than the
  opponent: the bar is half the categories (7 of 14), since each chance counts a tie as half
  (2026-12-05 fix; the old 7.5 bar showed an even matchup as ~39 %). Replaced the 10 %
  `CLOSE` tag, which ignored how much each category swings. Rate stats (GAA, SV%) use the
  same formula on their weekly values; rough, but in the right direction.
- **Win chance by player simulation** (2026-12-05, `analysis/win_sim.py`; replaces the
  swing formula above for the Projection page and the add/drop preview). Each player's
  remaining games are drawn from his per-game rates 500 times (Poisson goals and assists,
  points = their sum, PPP a share of points, lumpier PIM, goalies start by start share and
  win less when they allow more), and both teams' totals are compared. One simulated week
  holds every category, so linked categories move together and the week chance comes
  straight from the draws. Backtest on two real seasons: week Brier 0.182 (old) → 0.155,
  and in simulated leagues it was the best of eight methods. Raw draws are overconfident
  early in the week (lineup moves, injuries), so chances are widened by a temperature
  c = 1 + k x (days left − 1)/6, k = 1.35 categories / 1.17 week, fitted on the real weeks
  (held out by season: Monday Brier improved both ways). Fixed seed per player key: the same
  page gives the same numbers, and a swap only redraws the players swapped. About 20 ms per
  team. No league swing needed, so chances show before any week is cached; a rate stat it
  doesn't model falls back to the swing formula. The waiver move icons still use the swing
  formula (cheap, per cell). Skater rates are last-30 pace until spec 050's projected pace
  lands (`pace=` argument). The working panel shows each side's 10th–90th percentile range.
- **Goalie starts and banked GAA/SV% in the projection** (2026-12-05, win-chance backtest:
  2 seasons of real league weeks, week Brier 0.182 → 0.161 with these fixes). A goalie's
  per-game line is scaled by his start share: last-30 games played over his team's NHL games
  in the same 30 days, capped at 1. Before, every goalie counted every team game, so tandems
  were projected double. Rate stats blend the banked week-to-date rate with the goalies'
  last-30 rates, the banked side weighted by the starts the roster's goalies have likely
  made already (share x team games played this week); before, the banked rate was dropped.
  The counts come from the NHL schedule (about five memoised calls for the 30 days), no
  Yahoo calls; if the NHL API fails, goalies fall back to the old way. Bench players still
  count: in real weeks, managers start them on nights starters sit, and leaving them out
  scored worse. Next candidates, per the backtest write-up: the spec 050 projection recipe
  and a player-level simulation for the chances.
- **Targets = bottom third of the league this season and Protect/Chase this week**
  (2026-12-04). Weak and still in play: the categories a pickup can change. They feed
  Find pickups, which links to the Waiver Wire with `?stats=…&period=Rest+of+week`.

- **Waiver move icons fetch the week projection only while Moves is on** (Carlin,
  2026-12-04). They need both teams' projected totals: about six Yahoo calls (scoreboard,
  teams, week stats, two rosters, last-30 stats). Fetched on demand, kept in memory for
  10 minutes per league and team (`web/routes/waiver.py`). Only Rest of week shows icons,
  since only there is a cell the player's line for this week. The icons ignore who you'd
  drop; the add/drop preview below covers that.

- **Add/drop preview reuses the same cached week** (Carlin, round 6, 2026-12-04). Tapping a
  Waiver Wire player opens a sheet: drop candidates ranked by week win chance after the
  swap (best first), then week chance and every category before and after
  (`analysis/add_drop.py`). The drop's banked stats stay; only his remaining games go. The
  add's last-30 line comes from the shared last-30 cache; if he isn't in it yet, one
  batch call fetches and caches him. His games left come from the roster's map or the NHL
  schedule. "Open Yahoo" links to the league home, since Yahoo's add-player URL isn't
  documented.

- **Projected pace replaces last-30 pace for skaters** (Carlin, 2026-12-05; spec 050).
  Backtest on three NHL seasons: last-30 pace predicted the next 1–3 weeks worse than season
  pace; season pace plus a little last-30, shrunk toward last season, beat both
  (`analysis/outlook.py`). Projection, Rest of week, the add/drop preview and move icons all
  go through `paced_for_roster`, which rewrites the last-30 rows to projected pace so
  `project_team_stats` is unchanged. Goalies keep last-30 rates (untested).
- **Running hot ↘ / cold ↗ marks** (Carlin, 2026-12-05). ↘ on any trendable stat, ↗ only on
  Shots and Hits (the only ones where "expect more" held up), never +/-. Player mark is ↘
  only. Top-half gate: across the page's pool on Waiver, across both rosters on Projection,
  the position average in the preview (one player has no pool).
- **Move planner on Projection, option B** (Carlin, 2026-12-05). Activate (healthy player
  in an IR slot) or tap one of my players to drop him; a sheet ranks every drop by the week
  win chance after, for the rest of this week or next week. Picked over a free-form compare
  tray and a whole-page "plan mode". The maths is `analysis.add_drop.compare_rosters`, shared
  with the add/drop preview; `analysis/moves.py` builds the rosters. Players in IR slots aren't
  offered as drops (dropping them frees no active spot).
- **Next week's win chance costs ~3 Yahoo calls, only when asked** (Carlin OK'd, 2026-12-05).
  Next week's scoreboard, the opponent's roster and their last-30 stats (season/last-season
  totals go through the shared cache). Made only when the planner's Next week is opened and
  memoised 10 minutes per copy (`web/routes/moves.py`). Games come from the NHL schedule.
  The demo replays its week's schedule a week later against the same opponent.
- **The add/drop preview has the same Rest of week / Next week switch** (Carlin, 2026-12-06).
  Next week reuses the planner's week (`web.routes.moves.next_week` and its 10-minute memo),
  so it adds no Yahoo calls beyond the planner's; the add's games come from the schedule.
  Drops are listed best first without a "best" tag, as in the planner.
- **Projections count only the games a player would be in the lineup for** (spec 051;
  Carlin, 2026-12-05: lineups are daily). Each night fills the league's starting slots
  best projected value first; the rest sit. Applies everywhere `project_team_stats` and
  `simulate_team` run (pass `lineup=`; `schedule_kwargs` threads it). Slots come from the
  `/settings` call already made; without them, or without the nightly schedule, every team
  game counts as before.
- **Season and last-season totals live in the shared cache** (Carlin, 2026-12-05).
  `ww_seasonstats__<scope>` refreshes daily; `ww_prevseasonstats__<prev game>_<scope>` never
  expires, since last season can't change. Only players missing from the file are fetched
  (25 per call); players Yahoo has nothing for are stored with 0 games so they aren't asked
  for again. Waiver season totals come free with the pool call.
- **Rising players on the Waiver Wire** (2026-12-06, Carlin asked for "players on the up").
  A Rising toggle keeps players whose last-30-day pace across the ranked categories is at
  least 15 % over their season pace *and* whose projected pace (spec 050) is at or above
  season pace (`analysis/rising.py`). Backtest on NHL logs 2023-24 and 2024-25, waiver-level
  skaters (outside the top 170 by reputation, top 75 by projection), next 1 and 3 weeks:
  those risers beat their season pace by +9.5 to +14 % (rest: about 0 to +3 %), and their
  projected pace was within 2 % of what they did. Their last-30 pace still overstated them
  by about 15 %, so Rest of week (projected) is the honest number to rank them by. A surge
  last season doesn't back fell back to season level, so it's left out. As a list, risers
  still produce less than the plain top of the pool: Rising is for spotting movers, not a
  better ranking. Ranking by last-30 pace alone was worse than season pace in every test.
  Risers are often not top 25 on the season yet, so Rising also fetches the top 25 by the
  last 30 days per ranked stat (`sort_type=lastmonth`, cache slice `ww_recent__…`, daily),
  only while the toggle is on. Scripts and results: project files
  `analysis/rising-backtest/`.
- **The Waiver Wire ranks skaters or goalies, never both** (Carlin, 2026-12-06: mixing
  them "usually just shows goalies first"). A Skaters/Goalies switch replaces the G
  position chip; position and category chips follow it, and the server drops the other
  group's categories, so picks for the hidden group are kept for when you switch back.
  Groups are Yahoo position types (`analysis/player_groups.GROUPS`); a category Yahoo
  counts for both (goalie Assists) ranks with skaters. Opens on the group of the first
  suggested category; `?group=G` picks one in a link. Rising is skater-only, so hidden on
  Goalies.
- **Players not on an active roster are hidden on the Waiver Wire**: Yahoo status `NA`
  (Not Active: minors, unsigned) and `IR-NR` (non-roster). Long-term IR stays, as a stash
  option for leagues with IR slots. Dropped before the last-30 fetch, so no extra calls.
- **Shutouts are never suggested** (Carlin, 2026-12-06: "almost random"). Neither the
  Waiver's opening categories nor Projection's Find pickups include them
  (`player_groups.RANDOM_CATEGORIES`); you can still pick the chip by hand, and Projection
  still highlights it as a weak spot.
- **Waiver "Next week" ranks on projected pace x games next week, with no opponent
  lookup** (2026-12-06). It reuses Rest of week's maths (`project_rest_of_week`) over next
  week's NHL schedule. Next week's dates come from one scoreboard call for current week + 1,
  kept in memory for the day (none past `end_week`). Week impact stays on Rest of week,
  because next week's impact needs the next opponent (the add/drop preview's Next week does
  that, and a tap from the Next week table opens the preview there).

## Testing

- **Fixtures only, no live Yahoo calls in tests.** There is no runtime "pretend it's week N"
  override; use captured fixtures and demo mode for off-season work (2026-07-03).
- **Patch the importing module's namespace** (e.g. `data.leagues._get`, not `data.client._get`)
  (2026-03-03). See `docs/LEARNINGS.md` for the demo-route exception.
- **Test modules are named for the feature they cover; the shared session-DB harness lives in
  `tests/helpers.py`** (2026-07-26, location changed 2026-11-14). It is a plain module rather
  than `conftest.py` because tests import its functions directly (`make_db()` applies the
  real `db/schema.sql`; `insert_session()` seeds a valid session), and conftest is not meant
  to be imported.
