# Learnings — Fantasy Hockey Waiver Wire

Recurring gotchas that a model or new contributor can't guess from the code. Read this
before touching `data/` or `analysis/`. Only add entries that would affect future, unrelated
work, not one-off bugs. Prune entries once the architecture makes them irrelevant.

---

### xmltodict single-item collections: always normalise with `_as_list()`

When a Yahoo API collection has exactly 1 item, `xmltodict` returns a dict instead of a
list. Never index a Yahoo collection directly — normalise via `_as_list()` from
`data/client.py` first. Known to affect: stat categories, `stat_position_type`, teams,
per-week stat lists.

### Stat values need `_coerce()` — never assume numeric

`stat['value']` can be `'-'` (player didn't play) or `None`, not just a number. Coerce
to `0.0` via `_coerce()` from `data/client.py` before any arithmetic or DataFrame load.

### Team-week GAA / SV% is `'-'` before a team's goalies play, and it is not 0

`_coerce()` turned it into 0.00, which ranked a goalie-less team *best* in GAA on the
in-progress week (seen live 2026-12-02). `get_all_teams_week_stats` now maps `'-'` to NaN for
rate stats; NaN is unranked and renders as a dash. Also: real league team stats did not include
`stat_id == '0'` (games played) at all, so the `games_played` column can be absent.

### Stat position types: `<position_type>` inside `<stat_position_type>`

Live `/settings` stats look like `stat_position_types.stat_position_type.position_type = "P"`
(older fixtures used `stat_position_type` for the inner field; the parser accepts both). Whether
Assists counts for goalies is a league setting: in the 2026 league it is `P` only, so the
Projection goalie table correctly has no Assists column there.

### `stat_id == '0'` is games played, not a scoring category

Don't let it leak into ranking calculations; handle it specially in per-game maths.
Related: `is_only_display_stat == '1'` marks non-scoring display stats — filter using
`is_enabled`.

### GAA (`stat_id == '23'`) must be recomputed for lastmonth

Yahoo returns *season* GAA even when `type=lastmonth` is requested. Recompute as
GA / games_played — see `data/players.py` ~lines 289–293 for the reference
implementation.

### `display_position` is composite

Values like `"C,LW"` — split on comma before filtering by position.

### Player `status` values

`""` (healthy), `"DTD"`, `"GTD"`, `"O"`, `"IR"`, `"IR-LT"`, `"IR-NR"`, `"NA"`, `"SUSP"`.
A player's status and his roster slot are independent: managers often leave an injured
player in an active or bench slot, so excluding IR *slots* alone still projects injured
players. `analysis/projection.is_out()` checks the status (2026-12-02).

### `num_teams` and `current_week` ride along on the leagues call

The `users;use_login=1/games;game_keys=…/leagues` response carries each league's `num_teams`
and `current_week` with the rest of its metadata, so the league picker shows them for free.
Our fixtures predate them; `get_leagues()` reads both with `.get()` and stores `None` (shown
as an em dash) if Yahoo leaves one out. Not yet checked against a live response (2026-12-02).

### Bulk endpoints over per-entity loops

Never make N per-entity Yahoo API calls when a collection endpoint exists. Example:
`/league/{key}/teams/stats;type=week;week={w}` fetches every team's stats for a week in
one call. When adding a new fetch, check `data/client.py` and the Yahoo docs for a
collection endpoint before defaulting to a loop.

### Read parquet through an open file handle, not a path

`cache.read()` opens the file and hands the handle to `pd.read_parquet`. Given a path,
pyarrow (seen with pandas 3.1 / pyarrow 26; the cache now uses fastparquet) may open the file more than once; if a
concurrent write's `os.replace()` lands in between, the read sees a mix of two files and
raises `OSError: Unexpected end of stream`. One handle pins one inode, so atomic replace
stays safe. `tests/test_cache.py::test_reads_during_concurrent_writes_never_observe_a_partial_file`
catches a regression.

### Tests must patch the importing module's namespace

Data modules import helpers by name (`from data.client import _get`), which binds the
name in the importing module. Patching `data.client._get` has no effect on them — patch
`data.players._get`, `data.leagues._get`, etc. (See DECISIONS.md 2026-03-03 entry.)

**Exception — the demo data module.** The route modules import `from data import demo as
demo_module` and call `demo_module.get_matchups()`. The function name is looked up on the
`data.demo` module object at call time, not bound into the route module, so the rule
above inverts: patch `data.demo.get_matchups`, **not**
`web.routes.overview.get_matchups`. Patching the route module for a demo handler fails
silently — the handler still gets the real snapshot, so a test meant to exercise an
empty-state branch quietly runs against the populated one and passes while guarding
nothing. Check whether a route binds the function name or goes through a module object before
choosing a target.
(The working pattern is in `tests/test_demo_overview_routes.py` lines 11-12.)

### Purge `__pycache__` between mutation probes, or CPython replays the previous result

CPython invalidates a `.pyc` on source **size + mtime**, not content. Mutation probes that
delete one same-length line at a time (e.g. the four 77-byte `**shell_context(...)` lines in
`web/routes/overview.py`) produce successive source files of identical size, and when two
probes land in the same second the cached bytecode is reused — the run reports the *previous*
mutation's result. `pytest -p no:cacheprovider` does not help: it governs pytest's own cache,
not CPython's bytecode cache. Delete every `__pycache__` between mutations
(`find . -name __pycache__ -type d -not -path "./.venv/*" -exec rm -rf {} +`). This has happened
before: a QA pass certified the wrong test as a branch's guard.

### Off-season → no live data; week-keyed feature pages only show empty states

During the NHL off-season (roughly mid-April to early October), live Yahoo data for week-keyed features is
empty or stale: matchups, weekly scoreboards, `type=lastmonth` player rates, and
`schedule.get_remaining_games` (which counts games from today forward) all return
nothing meaningful. The app fetches **live snapshots by default** (`current_week` is read
live from `league["current_week"]` — `data/client.py:145`; available waiver player pools
are cached with a 24 h TTL, so an off-season fetch caches an empty/stale pool for a day
unless `CACHE_DIR` is cleared). Consequence: an authenticated live visual test or
QA pass of any week-keyed page (Week Projection 029/030, matchups) can only exercise the
empty/placeholder state — it cannot validate real compute against live data. **Demo mode
(`data/demo.py`, snapshotted at `snapshot_week`) is the current answer for a *visual*
check**, but it does not exercise the authenticated live-fetch code paths in
`client.py` / `cache.py`. There is deliberately no runtime past-week override (see `docs/DECISIONS.md` § Testing);
the fallback is captured fixtures, listed as an idea in `docs/TODO.md`.

### Yahoo "lastmonth" games_played is appearances, not team games

For goalies, `games_played` in `type=lastmonth` counts games the goalie appeared in. Dividing
by it gives a per-start rate; multiplying that by the team's games left assumes he starts
every game. Scale by start share (games played / team games in the same 30 days) instead,
see `analysis/projection.start_share`. Team games come from the NHL schedule; the window has
breaks (All-Star, Olympics) so a fixed ~14 is wrong for weeks at a time.

### Week-to-date GAA/SV% are rates; blend, don't replace

The live week stats give GAA and SV% as rates ('-' becomes NaN before any goalie has
played). Yahoo gives no week-to-date goalie minutes or shots, so the projection weights the
banked rate by the goalie starts the roster has probably made (share x team games played
this week). Replacing it with the goalies' last-30 average made GAA no better than a coin
flip by Friday in the backtest.

### Last season's player stats: ask for last season's player key

Yahoo player ids carry over between seasons but keys are game-scoped (`465.p.6386` this
season, `453.p.6386` last). `/players;player_keys=453.p.…/stats` returns last season's
totals; `data/players.fetch_prev_season_batch` maps them back to this season's keys. Last
season's game key comes from `/game/{key}` (its season) then
`/games;game_codes=nhl;seasons={season-1}`. Checked live 2026-12-05 (2026-27 = game 477,
last season = 465).

**One unknown key fails the whole batch.** A player with no last-season record (a rookie)
appears to make Yahoo answer `400 Bad Request` for the whole call, not just leave him out (seen live: a 23-key roster batch failed every time while single-player calls worked). Until
2026-12-05 that silently dropped every roster batch with a rookie in it, so priors fell back
to position averages and nearly every good player showed a running-hot ↘ (projected pace
dragged toward an average skater). `fetch_prev_season_batch` now splits a rejected batch in
half until the unknown keys are isolated; they are cached as "no last season" for good.

### A player in an IR slot is `on_ir`; his `status` is separate

`roster_slot` is where the manager put him (`IR+`, `BN`, `C`); `status` is Yahoo's injury
code. A healthy player can sit in IR+ (`on_ir` true, status empty), and Projection then
counts him as out. To plan bringing him back, copy him with `on_ir` false
(`analysis.moves.roster_after`) rather than changing the roster dicts in place: the week
inputs are memoised and shared.

### League player lists leave games played out

The league-scoped players call (`/leagues;league_keys=…/players;…;out=stats`, the Waiver
pool) returns only the league's scoring stats: no stat 0, so no `games_played`, even though
`_parse_stats` asks for it. The player-scoped call (`/players;player_keys=…/stats`) does
include it. The Waiver route therefore takes season totals with games played from the
shared season cache (`web/outlook.live_season_stats`) for the pool's skaters. Without it the
Waiver page had no projected pace and no marks at all (2026-12-05). The fixture
`players_page_season.json` does carry stat 0, so tests didn't catch it.

### Cell-by-cell pandas access is slow enough to show on every page

`df.at[row, col]` costs about 25 µs. The all-play record compared every pair of teams on
every category that way: about 190,000 lookups for a 12-team, 14-week season, 1.4 s per call,
and the Overview called it three times (3.6-4 s per page on Vercel, 2026-12-06). Over numpy
arrays (`analysis/season.all_play`) it takes about 5 ms. Loop over plain arrays or vectorise
whenever a loop is nested over teams, weeks or categories.

### Android's PWA splash stays up until the page's first visible paint

Chrome on Android shows its own splash (icon on `background_color`) at launch and hides it on
the first visually non-empty paint or the load event. A launch screen that fades in from
opacity 0, or whose text waits on a `font-display: block` font, paints nothing visible at
first, so the splash can cover it entirely. The launch screen draws fully on frame one and
waits for its load event before moving on (`web/static/launch.html`).

### Service worker navigation preload duplicates a request you hand over

With `navigationPreload` enabled the browser sends every in-scope navigation to the server,
even one the worker then answers from memory. The launch screen's repeat request for its own
page reached the server twice (once as preload, once as the handed-over first request) until
preload was turned off in `web/static/sw.js`. Playwright's `page.screenshot()` and
`waitForSelector` also wait for a pending navigation, so to capture the launch screen use a
CDP `Page.captureScreenshot`.

## Styles and demo data

- **Demo season totals are 2025-26 through 2026-03-31, not the demo week.** The snapshot's
  season pool matches NHL game logs to that date exactly (and the projection pair's "last 30"
  rows are season-to-date too). `games_played` and `players_prev_season.parquet` (2024-25)
  were added from NHL game logs by name (spec 050 backtest scripts); rookies have no row.
- **Demo last-month rows have no names or positions.** `data/demo.load_lastmonth_pool()` is
  stats-only, like the live last-month fetch; the waiver route joins names, team, positions and
  status from the season pool in both modes. Before 2026-11-05 the demo skipped that join and
  rendered blank player cells.
- **The demo's `games_remaining.json` was all zeros** (snapshot taken after the week ended). It
  holds the 26 teams from `projection_pair_data.json`, the same week the Projection demo uses,
  plus six edge-case teams (0 and 4 games) added by `scripts/add_demo_edge_cases.py`.
- **Part of the demo snapshot is hand-made edge cases.** `scripts/add_demo_edge_cases.py` adds
  derived (not real) last-30 rows for D and G, every Yahoo status code (`IR-LT`, `IR-NR`, `SUSP`,
  `GTD` and the rest), 0- and 4-game weeks and an accented name. Re-running
  `scripts/generate_demo_data.py` overwrites them, so run the edge-case script straight after.
  Roster slots in `projection_pair_data.json` are hand-edited too: Jack McBain sits healthy
  in IR+ (my team) and Zach Hyman is OUT in an IR slot (opponent), both with `on_ir: true`.
- **Yahoo seems to strip accents from player names** ("Teuvo Teravainen", "Charle-Edouard
  D'Astous" in the snapshot). Don't rely on it: the demo carries one accented name
  so templates are checked against them.
- **`.gitignore` ignores `package.json` and `package-lock.json` everywhere.** The style tooling in
  `web/styles/` is committed with `git add -f`.
- **Class names built in templates are invisible to Tailwind.** `pchip-{{ pos }}` or
  `s{{ level }}` never appear literally, so the build purges them unless they are in the
  `safelist` in `web/styles/tailwind.config.js`.
- **A dict key named like a dict method shadows nothing in Jinja: the method wins.**
  `you.values[col]` resolves `dict.values` (a method), not the `"values"` key, and fails with
  "'builtin_function_or_method object' has no attribute …". Avoid keys such as `values`,
  `items`, `keys`, `get` in template contexts. Likewise a macro named like a context variable
  (`chart`) hides that variable inside the template.
- **New Tailwind classes need a rebuild.** The committed `web/static/app.css` only contains
  classes Tailwind found in `web/templates/**`; a class added without `npm run build` silently
  does nothing.
- **`font-cond` / `.label-cond` is DM Mono now, not a condensed face** (2026-12-04 reskin). The
  name stayed to avoid churn. DM Mono is much wider than Barlow Condensed, so label sizes were cut
  by about 1.5 px and phone rows shrink the puck and meta line (`.pg-top`); check long names on a
  390 px phone after touching that row. Weights the font files don't have (DM Mono 600/700) are
  not faked because `body` sets `font-synthesis-weight: none`, so they render at 500.
- **Put page scripts outside `{% block title %}`.** base.html wraps that block in `<title>`, so
  a `<script>` inside it is shown as text in the browser tab and never runs. Put page scripts in
  `{% block head %}` or at the end of `{% block content %}`.

### Supabase pooler: no prepared statements; store epoch seconds as DOUBLE PRECISION

`DATABASE_URL` is Supabase's transaction pooler (port 6543), which can't keep prepared
statements between transactions, so the pool sets `prepare_threshold=None`. Use the pooler
URL, not the direct one: Vercel copies come and go and would exhaust direct connections.
Token expiry times are float epoch seconds; Postgres `REAL` is 4-byte and would round them,
so `db/schema_postgres.sql` uses `DOUBLE PRECISION`. Postgres tests in
`tests/test_hosted_storage.py` run only with `TEST_DATABASE_URL` set (a scratch database;
they drop the tables).

### pyarrow was most of the Vercel bundle; the cache uses fastparquet

A trial `vercel build` (2026-12-05) came to ~285 MB: pyarrow 158 MB, pandas 68 MB, numpy 67 MB,
which needed Large Functions (`VERCEL_SUPPORT_LARGE_FUNCTIONS=1`) and made every cold start
load it. On 2026-12-06 (Carlin's OK) the cache and demo snapshot moved to fastparquet
(~15 MB with its codecs) through `data/parquet.py`. The files are still parquet, so entries
pyarrow wrote read back unchanged. Two quirks: fastparquet returns text columns as `object`
(`parquet.read` converts them back to `str`), and pyarrow reads a nullable `Int64` column
fastparquet wrote as `float64`. Keep pyarrow out of the dependencies: pandas picks it up
silently as its default engine and string backend if anything installs it.

### Supabase pooler host is per project, and the error for a wrong one is misleading

The shared pooler host is not always `aws-0-<region>`: this project's is
`aws-2-us-east-1.pooler.supabase.com`. On the wrong host every login fails with
`(ENOTFOUND) tenant/user <user>.<ref> not found`, which reads like a bad role name. The right
host answers `password authentication failed` to a wrong password. Copy the host from the
dashboard's *Connect* panel. The pooler can't be reached from the cloud dev container (raw TCP
is blocked), so test connections from a Vercel deployment.

### Waiver pools only hold the top 25 on the season

`fetch_season_pool` asks for the top 25 available by each ranked stat with
`sort_type=season`, so the Last 30 days view only re-ranks players who were already good
over the season. A player whose role grew a month ago rarely makes that list. Yahoo's
`sort_type=lastmonth` sorts by the last 30 days instead; the returned stats are still season
totals. The Rising filter uses it (2026-12-06); not yet checked against a live response.
