# TODO

The single list of open work. Keep each item to a line or two; put long design notes in
`docs/specs/`. Remove items when they ship (git history is the record).

The previous trackers (`docs/ROADMAP.md`, `docs/backlog.md`, `docs/improvements.md`, and
`tickets/`) were folded into this file on 2026-11-04. Their full text is still available:
`git show 409b7ab:docs/backlog.md` (or `ROADMAP.md`, `improvements.md`, `tickets/...`).

## Launch for friends (owner steps)

Hosting is Vercel + Supabase at hockey.carlinleung.com (docs/DECISIONS.md 2026-12-05).
Step-by-step in RUNNING.md "Deploying".

- [ ] Create the Supabase project (region `us-east-1`) and copy its transaction pooler URL.
- [ ] Create the Vercel project from this repo; set `DATABASE_URL`, `YAHOO_CLIENT_ID`,
      `YAHOO_CLIENT_SECRET`, `YAHOO_REDIRECT_URI`, `HTTPS_ONLY=true`.
- [ ] Add `hockey.carlinleung.com` to the Vercel project and its DNS record.
- [ ] Add `https://hockey.carlinleung.com/auth/callback` in the Yahoo developer console.
- [ ] Check `/health`, `/demo/overview`, and sign in.
- [ ] Decommission the Streamlit Community Cloud app.

## After launch

- [ ] Delete the Streamlit-only functions plus `_pending_states` in `auth/oauth.py` (the rest
      of the Streamlit prototype was removed 2026-12-05).
- [ ] Add CI: a GitHub Action that runs `pytest` (Vercel already deploys on push to `main`).
- [ ] UI redesign, one page at a time, per `docs/ui-brief.md` (what each page does) and
      `docs/design-system.md` (how it looks). Waiver Wire, the app shell and the built
      stylesheet are done, plus Leaderboard, Head-to-Head and Projection (2026-11-15), and the
      landing page and league picker (2026-12-02). Every page now follows the system theme.

## Next features

- [ ] **Rank waivers on projected stats** (schedule-aware) instead of raw recent production.
      Intended to surface "hidden gems": a 4-game journeyman outranking a 1-game star is the
      point. Likely supersedes a simpler "games this week" ranking weight.

- [x] **Player outlook: projected pace and running hot ↘ / cold ↗ marks** (spec 050, built
      2026-12-05). Still to do: check the last-season call (`{prev_game_key}.p.{id}`) against a
      live Yahoo response on the owner's Mac; goalies still use last-30 rates.

- [ ] **Daily lineup fit** (Carlin, 2026-12-05: lineups are daily, set until each game
      starts). Projection counts every healthy player for every game, even on nights with
      more players than active slots. Fill each night's lineup by projected value using the
      league's roster positions (should be in the `/settings` response already fetched; check
      live), so "would sit" nights stop counting, on Projection and in the move planner
      (hatched days in the mockups). Needs a short spec first: it changes Projection's numbers.

## Known issues

- None open. Add new ones here.

## Backlog

- [ ] Catch players going hot or cold for real (owner, 2026-12-05). Separate from spec 050's
      outlook marks, which flag numbers running above or below a player's usual level. Here the
      goal is a genuine change in skill or role. Spec 050's backtest found that recent form alone
      predicts poorly, and ice time, power-play minutes and trades didn't help either (write-up:
      https://claude.ai/artifact/1mmqWoKkXw7LQx3Xq9rNf6). Linemate and power-play unit data are untested.

- [ ] Waiver "Rest of week": show how each number was reached (owner idea, 2026-12-02), e.g.
      on hover or tap, "0.4 goals/game (last 30) × 3 games left = 1.2". Today only the result
      shows, so a high number can't be told apart from a hot streak or a heavy schedule.

- [ ] Rethink the Projection CLOSE tag (owner considering, 2026-12-02). Today it marks gaps under
      10% of the larger total. Checked against weeks 1 to 9: one waiver pickup moves G, A, P,
      PPP, SOG and BLK by about 4 to 8% of a team-week (10% fits), FW, Hits and PIM by 12 to 18%
      (10% is too tight), and a percentage doesn't work for +/-, Wins or Shutouts (+/- is CLOSE
      in 3% of pairs). Options: a per-category "one pickup" yardstick, or show the spread
      (variance) of each roster's projected contribution instead of a CLOSE flag.

- [ ] Per-player variance and category win chances on Projection (owner idea, 2026-12-04).
      Work out each player's per-game spread (from game logs, or a Poisson-style estimate from
      their rate), add it up per roster, and show a likely range per category plus a "chance to
      win" for each category in the week projection. Could replace the CLOSE tag above. Mockup D
      in `design/projection-contributions/` (project files) sketches this. Check with the owner
      before adding per-player game-log calls (rule 3).

- [ ] Variance-aware projected totals (owner idea, 2026-12-04). Use each player's spread when
      projecting a week, not just their average, e.g. weight steady players over streaky ones or
      show totals as a range (low / likely / high). Depends on the per-player variance above.

- [ ] Encrypt the Yahoo tokens stored in SQLite (owner: backlog, 2026-12-02). Fine for friends;
      do before opening to strangers. Needs a key env var and a crypto dependency, so check with
      the owner on both. Sessions past the 30-day cookie are already pruned at startup.

## Test and code tidy-ups

- [ ] Move the per-file `ctx` fixtures (DB override + `TestClient`) into a shared fixture
      next to `tests/helpers.py`.
- [ ] Rename the remaining `*_qa.py` test modules for the feature they cover.
- [ ] Deduplicate projection route test scaffolding across three test files.

## Ideas (not planned)

- Trade analysis: how does my average category rank change if I swap player A for B?
  `analysis/matchup_sim.py` and `team_scores.avg_ranks()` are the starting points.
- Historical player-performance store for the owner's own analysis/ML. Note today's pool
  data is top-25-available only, so it's a biased sample.
- Capture a real past-week Yahoo response set as test fixtures, next time there's live access
  in season.
- Demo snapshot tooling: regenerate `demo/data/` from a live season
  (`scripts/generate_demo_data.py` is the starting point).
- Add/drop preview follow-ups: link straight to Yahoo's add/drop page once its URL is
  confirmed; count only games from the day the add takes effect (Yahoo often makes adds
  effective tomorrow).
- Wider launch (strangers signing in) and paid access. Paid access needs a check of Yahoo's
  commercial terms first.
