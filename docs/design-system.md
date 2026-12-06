# Design system

The visual direction for the UI. `docs/ui-brief.md` says **what** each page does; this file
says **how it looks**. Layout settled with the owner on 2026-11-05; reskinned to the cardboard look on 2026-12-04.

Mockups (private claude.ai artifacts, owner access):
- Waiver Wire, desktop and phone: https://claude.ai/artifact/13huj8FN8Cw4CM9Ay2CJqX
- Landing, league picker, Leaderboard, Head-to-Head, Projection: https://claude.ai/artifact/2rf4w5gNqwrjSCx3MjuMZN

## Direction in one line

**Cardboard reskin (2026-12-04).** A retro-modern look "between atuin.sh and oxide.computer",
dressed as the back of a 1970s hockey card: cream stock and navy ink in light, warm umber
"cardboard" with a sage accent in dark. Bricolage Grotesque for names and titles, DM Mono for
every number and label. Rank is still shown by **shading the cell**, never by colouring the number.
Mockups and every option considered: https://claude.ai/artifact/TM9Evk2e4WfSqp751m4sv7 (combo 1,
cardboard dark, round 3 card details). The earlier navy "pro terminal" palette is in git history.

## Principles

1. **The table is the product.** Every page is a dense table; nothing trades rows for whitespace.
2. **Shade, don't paint.** "Better in this column" = a darker cell of one hue (four steps), plus
   bold on the best. Win/loss reuses the same shade for the winner and dims the loser.
3. **Nothing relies on red vs green.** Direction uses arrows (▲ ▼) as well as colour; injuries use
   a filled tag for IR/OUT and an outlined one for DTD.
4. **One accent.** Accent marks selection, the top pick, and "you". Everything else is neutral,
   except position chips, which have their own five colours (owner's call, 2026-11-08).
5. **Card details are quiet.** Frame, grain, name bar and totals line are the only nods to the
   card. No mascots, sweaters, team colours or cartoons.
6. **Light and dark are both first-class.** Dark is the default; light mirrors it.

### Declutter principles (owner, 2026-12-05)

From the declutter audit (https://claude.ai/artifact/WvKdkcNCg5aoZGMWcpDnd7). They add to the six above.

1. **Say it once.** Each fact appears once per screen: a count in the name bar or the status bar, not both plus the footer.
2. **One mark per meaning.** Shape + colour on one mark (▲ in blue, a coloured level icon) is fine; two separate marks for the same fact is not.
3. **Overview first, details on demand.** Phones show the summary line; stats, workings and keys open on tap.
4. **The first phone screen answers the page.** Title, the answer, the main control. No intro paragraph above it.
5. **Explain on request.** Intro sentences and keys sit behind an ⓘ (`info_btn` macro); any key left in view is a few words. No worse-to-better shading legends: darker = better is learned once.
6. **Same word everywhere.** Nav label = page title. One abbreviation per stat, Yahoo's: G A P +/- PIM PPP SOG FW HIT BLK W GAA SV SHO.
7. **Precision fits the decision.** Averages to one decimal at most, win chance in whole %, GAA two places.
8. **Thumb first on phone.** Main pages in reach, 44 px targets, sheets rise from the bottom.
9. **Colour flags what needs you.** Neutral by default; colour marks you, targets, levels and things to do.
10. **No blank screens.** Every page opens with a useful default.
11. **Remove before you add.** A new element replaces one, or earns its place against the five questions.

## Tokens

Defined once as CSS custom properties in `web/styles/app.css`; Tailwind classes reference them
(see "Wiring" below). Dark is the default; light applies under `prefers-color-scheme: light` or
`data-theme="light"`.

| Token | Dark (cardboard) | Light (cream) | Use |
|---|---|---|---|
| `--bg` | `#141110` | `#f3ead3` | Page behind the app |
| `--app` | `#1a1613` | `#fefaf1` | App body |
| `--panel` | `#211c18` | `#fbf6ea` | Tables, cards, header |
| `--panel-2` | `#26201b` | `#f5edd8` | Row hover, table status bar |
| `--line` | `#3b332b` | `#073642` | Borders, card outline |
| `--line-2` | `#2b241f` | `#e6dfcb` | Row dividers |
| `--fg` | `#e3dacb` | `#15323b` | Body text, numbers |
| `--strong` | `#f6efe2` | `#073642` | Names, headings, card frame, header rules |
| `--muted` | `#9c9080` | `#586e75` | Labels, meta |
| `--dim` | `#655a4f` | `#a3a897` | Em dashes, losing values |
| `--accent` / `--accent-fg` | `#a9b892` / `#1a1613` | `#1b6395` / `#fefaf1` | Selection, top pick, "you"; text on accent |
| `--accent-soft` | `#2c2f22` | `#dbe7ee` | Selected row / chip fill |
| `--pos-bg` / `--pos-fg` | `#f6efe2` / `#1a1613` | `#073642` / `#f5edd8` | Position pucks, name bar |
| `--h4` … `--h1` | sage at 36 / 21 / 11 / 4.5 % | blue at 34 / 20 / 10 / 4 % | Rank shading, best → worst |
| `--up` `--down` `--dtd` `--inj` | `#8db5b1` `#e0a060` `#e2c48a` `#e0784a` | `#1b6395` `#b85600` `#9a6a00` `#a43d12` | ▲ / ▼, DTD outline, IR/OUT fill |
| `--pc-c` `--pc-lw` `--pc-rw` `--pc-d` `--pc-g` | `#7fb0d8` `#b5c46a` `#b9a3f0` `#e2c48a` `#e89a7a` | `#1b6395` `#586500` `#6c4bb0` `#8a6400` `#a43d12` | Position chips C / LW / RW / D / G |
| `--grain` | cream at 4.5 % | navy at 5 % | Card-stock dot grain on panels |

Never hard-code `#fff` on an accent fill: use `--accent-fg` (dark mode's accent is light).

### Type

| Role | Face | Where |
|---|---|---|
| Sans | Bricolage Grotesque 500/600/700/800 | Names, headings, sentences; 800 for page titles (`.page-title`, 30/38 px) and big numbers |
| Mono | DM Mono 400/500 | Every number, meta lines, status bars |
| Label (`font-cond`, `.label-cond`) | DM Mono 500, caps, `letter-spacing: .08em` | Nav, column headers, filter labels, tags |

The Tailwind family is still called `cond` (it was Barlow Condensed) so templates didn't churn;
it now points at DM Mono. `font-synthesis-weight: none` stops browsers faking bold weights.
Filter labels get a sage `❯` prompt (`.flabel`).

Scale: 11 (labels, meta) · 13 (table numbers) · 14 (names, body) · 30/38 (page title).
Numbers are right-aligned with `font-variant-numeric: tabular-nums`; counting stats are integers,
rate stats (SV%, GAA) two or three decimals, missing values an em dash in `--dim`.

Both faces are self-hosted (`web/static/fonts/`, latin + latin-ext, SIL OFL licences alongside),
copied from `@fontsource` by `web/styles/copy-fonts.mjs`.

### Spacing and shape

- 4 px base. Table rows 36 px tall (32 on the Leaderboard), cell padding 0 × 10 px.
- Radius: 2–3 px on tags, 4 px on chips and buttons, **9 px die-cut corners** on framed panels.
- Borders 1 px `--line`. No shadows.

### Card details

| Piece | Spec |
|---|---|
| **Card frame** | `.grid-panel`: 1 px `--strong` border, 9 px radius, a second 1 px `--line` outline 3 px outside it, and a faint dot grain (`--grain`). |
| **Name bar** | Macro `card_bar(title, no)` in `_components.html`: a `--pos-bg` bar with the title in caps and a boxed `No. 43` on the right, only for a real count or place (players, league position). Weeks go in the title ("Leaderboard · Week 14"). First child of each main panel. |
| **Totals line** | `tr.tot`: 3 px double `--strong` rule above, label in sans caps. Projection uses it for "Cats won" and the roster "Totals" (rate stats show a dash). |
| **Puck** | `.pos` is a 26 px round puck (22 px in phone rows); `.pos-brand` keeps the square FH mark. |

## Components

| Component | Spec |
|---|---|
| **App bar** | 52 px, `--panel`, bottom `--line`. Brand = "FH" position block + "Fantasy Hockey". League name in a mono outlined chip. Nav in condensed caps; active item has a 2 px `--accent` underline. |
| **Tab bar** (phone, below `md`) | Signed-in and demo pages: Overview, Waiver, Projection fixed at the bottom (`.tabbar`, z 30 so sheets cover it), 56 px tabs with a 21 px line icon over a condensed-caps label; the current tab is `--strong` with a 2 px accent bar on top. Pads by `env(safe-area-inset-bottom)` (viewport-fit=cover) so it clears the home indicator when installed; the body gets matching bottom padding. The app bar keeps only the brand and Log in / Logout; no hamburger menu. |
| **Position puck** | 26 px circle, DM Mono 500 12 px, `--pos-bg`/`--pos-fg`. Accent for the top pick or your own team. Leads every ranked list. |
| **Filter chip** | Mono 12.5 px, 1 px border, 4 px radius. Selected: `--accent-soft` fill + `--accent` border. |
| **Filter sheet** (Waiver Wire, below `md`) | The filters fold into one summary bar (`.wf-sum`): position and period in muted mono, then the ranked categories (`SOG · HIT · BLK`), and an accent **Edit**. Edit opens the same form as a bottom sheet (`.wf-sheet.wf-open`) over a scrim, with bigger chips and a **Done** button; Escape or a tap on the scrim closes it. The table updates live behind the sheet. Desktop keeps every pill inline. Chosen over dropdowns and a scrolling pill row (mockups: https://claude.ai/artifact/LSLHxFhVzVdHodVxSShqAB). |
| **Waiver table** (desktop) | `#` · Player (name, team, position chips, a status tag only when not healthy, trend mark; last-30 games played in the name's title) · Week (strip, then games left in mono 600, accent when some fall on off-nights) · ranked stats. No Elig, Status, GP, GR or OFF columns (declutter audit, 2026-12-06); without a schedule, a plain GR column. |
| **Waiver default** | With no `stats` in the link, the page opens ranked on your weak categories (bottom third over the completed weeks, `analysis.season.weak_categories`), Rest of week, and loads at once. A link with `stats` or `period` wins. |
| **Segmented toggle** | Season / Last 30 days / Rest of week, week ‹ › picker. Selected segment filled `--accent`, `--accent-fg` text. |
| **Tabs** | Condensed caps with a mono count (`SCREEN 248`). Active = `--strong` + accent underline. |
| **Data grid** | Panel with a mono status bar on top (a few words: the period) and an ⓘ that opens the key (`.grid-info`), and a footer for pagination only. First column sticky. Ranked-on columns get an accent underline in the header. |
| **Phone grid** (below `md`) | **No sideways scrolling: the stats are the point of the screen.** Each player is two lines: position block, name, team, position chips and status on top; every ranked stat on one shaded line underneath, lined up under a single header (`--n` columns). At 9+ stats the numbers drop to 11 px. The name line ends with `14 GP · 3 left` (games played last 30, games left this week). Rest of week values show one decimal. Classes `.pg-head`, `.pg-row`, `.pg-cells`. Chosen over a squeezed one-line table and a heat strip (mockups: https://claude.ai/artifact/HKCmHiRGreZQNkx6r8f6BN, option B2). With 11+ categories (Overview) the cells wrap onto two lines under a two-line head (`.pg-wrap`, `--cols` = half, rounded up). |
| **Position chip** | One chip per eligible position (`C,LW` → two chips), condensed 700 11 px, position colour on a 16 % tint of itself. The label is always shown, so colour is a second cue. Macro `pos_chips()` in `web/templates/_components.html`. |
| **Rank shading** | Classes `s4`…`s1` on cells, computed per column; `s4` also bold `--strong`. Lower-is-better stats (GAA) flip the order. No legend (owner, 2026-12-05). |
| **Status tag** | Condensed 700 11 px. Filled `--inj`: IR, IR-LT, IR-NR, OUT. Outlined `--dtd`: DTD, GTD, NA, SUSP and any other code (shown as Yahoo sends it). Healthy = em dash. |
| **Roster slot** (Projection) | Where the player sits in the lineup (C, LW, UTIL, BN, IR+…), kept apart from the status tag so a player never shows two injury-looking tags. Mono 10.5 px, `--muted`; plain for scoring slots, dashed box for bench and IR slots, accent box when a healthy player sits in an IR slot ("activate him to score"). Desktop: Slot column after Player. Phone: first item on the name line. |
| **Running hot / cold mark** | `icon("trend-down")` ↘ running hot (`--down`): projected pace ≥ 15 % below season pace, expect fewer. `icon("trend-up")` ↗ running cold (`--up`), Shots and Hits only. Name line shows ↘ when 2+ in-view categories run hot and none cold (`trend_mark`); ranked cells get a 5 px corner triangle (`trend_cell`, `.tc-hot` / `.tc-cold`). Legend in the grid bar only when a mark is on the page. Spec 050. |
| **Week strip** | `week_strip(days)` in `_components.html`, days from `analysis.off_nights.week_strip`. One 13 × 15 px box per day of the fantasy week with its letter (M T W T F S S) inside, so it reads as a week. White with a `--muted` edge = game; green (`--wk-off`, #3b7d3c light / #8fc27f dark) = off-night game; dashed `--line-2` = no game; 35 % opacity = already played. Today: a 1.5 px `--strong` outline only (Carlin, 2026-12-05: no underline, no special fill). Waiver Wire: replaces team, GP and "3 left · 2 off" on phone rows; a Week column on desktop (GR and OFF stay). A key in the status bar. |
| **Scoreboard** (Projection) | Name bar `WEEK 14 · JAN 5 – JAN 11` with `Mon · 7 days left` (no "No."). My projected category wins in 64 px sans on the left, theirs in `--muted` on the right, names in mono underneath. Centre: the chance to win the week (26 px) over a 150 px accent meter, condensed caps "chance to win", and "N tied" when there are ties. Replaced the three verdict blocks and the `CLOSE` tag (2026-12-04). |
| **Range table** (Projection) | Category, You, Likely gap, Them (winner `--strong` 600, trailer `--dim`, no shaded boxes), Win %, level icon. Likely gap sits between the two teams and leans toward whoever is ahead (left = you lead, right = they lead): a 260 px track (84 px on phone) with a centre line; the band is the likely range of the final margin (±1 sd), the dot the projected margin (accent when you lead). Tapping a counting-stat row opens "the working": top 3 players as pace × games = rest of week, "+ N more", then `banked + to come = total`. |
| **Targets** (Projection) | Categories you're weak in over the season (bottom third) that are still in play this week (Protect or Chase): the row gets `--accent-soft` and a 3 px accent edge (`.pj-tgr`), no caption, no season-rank column. **Find pickups for …** under the table. The level key sits behind the table's ⓘ. Replaced the categories strip (declutter audit, 2026-12-06). |
| **Roster rows** (Projection) | One line per player: slot, short name, team, position chips, status, trend, then the week strip and Activate. Your roster opens on the players to act on (activate, a sit night, day-to-day, ruled out in a lineup slot); **Show all N players** adds the rest; with none to act on it shows everyone and says so. The opponent's roster shows everyone. **Show stats** in each grid bar swaps in the projected per-player numbers and Totals (the phone two-line grid / desktop table). |
| **Win cells** (Compare sheet) | Winner `s3`, no arrows; ties stay plain. |
| **Levels** | Win chance → icon: Safe ≥ 85 % `lock`, Likely 65–85 % `check`, Protect 50–65 % `shield` (all `--up`), Chase 30–50 % `chase` (`--down`), Long shot < 30 % `long` (`--dim`). Classes `.lv .lv-{key}`; the names are built in templates, so they are in the Tailwind safelist. |
| **Buttons** | Primary = accent fill; secondary = panel + border. 4 px radius, sans 600 14 px. Classes `.btn`, `.btn-primary`; `.back-link` for "← Leaderboard"-style back links. |
| **Select** | Native `<select class="select">` styled like a chip with a drawn ▾ caret (Compare sheet team and week pickers). |
| **Week stepper** | `‹ [Week 14] ›` inside a `.seg`: `.seg-btn` arrows step, the `.seg-select` in the middle (accent fill) jumps. Arrows disable at the ends (Alpine). |
| **Leaderboard** | Position block (blue for #1), team, one shaded cell per category, bold Avg Rk after a divider. Rows 32 px. Shading by league position (`team_scores.rank_shade_levels`). Phone: one line per team (position, name, ▲▼, all-play on Season, Avg); tap a team to show its categories, each cell labelled with its abbreviation; **Show categories** opens every row. |
| **Icons** | 16-unit line icons in `currentColor`, 1.8 stroke, macro `icon(name, label)` in `_components.html`: `you` (filled person, accent) replaces the "You" text tag; `lock`, `check`, `shield`, `chase`, `long`, `info` are reserved for the win-chance levels. Icons carry a label for screen readers. |
| **You card** (Overview, Season and Week) | Name bar `YOU · TEAM` with the league position in the No. box. Left: percentile in league per category, in two columns: a track with a 50 line, a fill and a dot (accent; `--down` under the 34th percentile), no number on the dot and no 0/50/100 labels; a dotted leader runs from the dot to the season value on the right, and a light rule separates the two columns. Right: all-play record in 34 px sans, its all-play place, and one column per completed week stacked won (filled) / tied (half) / lost (outline), with a key. Stacks on phone. In Week view it covers the selected week: percentiles on that week's totals, the week's all-play as one row of boxes (one per other team), name bar No. box `Wk 14 · 8`. It lives in the week fragment, so the ‹ › stepper updates it. |
| **Season leaderboard** | Like the Leaderboard, on mean weekly totals over completed weeks: whole numbers (one decimal under 1), ▲▼ movement after the team name (`--up` / `--down`), Avg after a rule, then the all-play W–L–T. Footer names the weeks covered. |
| **My season** | Part of the Overview Season view since 2026-12-05 (Carlin merged the pages; `/season` redirects to `/overview#my-season`). Below the season leaderboard: "Your weekly rank" line chart and "Your rank by category" heat grid (`overview/_my_season.html`). The KPI tiles were dropped: the You card already shows position and all-play. |
| **Move icons** (Waiver Wire) | With **Week impact** on (switching it on also picks Rest of week), a ranked cell gets the level icon (13 px, 11 px on phone, before the number) when adding that player lifts the category a level this week from Protect or below, by at least 5 points of win chance. The **Moves** switch is a chip with a shield icon, off by default, at the end of the filters (inside the sheet on phone; the summary bar adds "Moves on"). Other periods show a one-line hint instead. It ignores who you'd drop. |
| **Week impact legend** (Waiver Wire) | While Week impact is on, a mono bar under the status bar names the icons (`shield` Protect, `check` Likely, `lock` Safe), or says that no one on this page lifts a category. |
| **Add/drop preview** (Waiver Wire) | Rows are tappable (`.pv-tap`, accent-soft hover). The sheet (`.pv-sheet`) is a bottom sheet on phones and a 520 px centred card from `md` up, with the scrim of the filter sheet. A Rest of week / Next week switch (`.mv-seg`, radios in the form, same as the move planner) with the week's dates and opponent, then the Add box (solid) and Drop select (dashed, options "Name · 64%", best first), then the week chance before → after in 32 px sans 800 with a coloured delta, then one mono row per category: before → **after**, delta coloured by whether the win chance rose (`--up`) or fell (`--down`), and the level icon, coloured only when the level changed. Esc, × and the scrim close it. |
| **Move planner** (Projection) | My team only. A healthy player in an IR slot gets a small primary **Activate** button after his name; every other player of mine is a `.pv-tap` row that plans dropping him. The sheet reuses the add/drop preview sheet (600 px from `md` up): `Activate · Name` or `Drop · Name`, a Rest of week / Next week toggle, the week chance before → after, then for Activate a list in phone-grid rows: **In** (accent-soft) with his stat line and week strip, then **Out · pick one**, every possible drop ranked by the week chance after (no "best" tag, Carlin 2026-12-05), each with a radio, slot box (dashed for IR slots), week strip, % and points change, and a stat line shaded per column across the drops (more = darker = costlier to drop). Top 5 shown, then "+ N more". Below, `Activate X, drop Y` and the add/drop preview's category rows. Drop-only: no list, and a **Find a replacement →** button to the Waiver Wire. Mockups: https://claude.ai/artifact/ExmsWwRPQxVV4ej874pnkA (option B). |
| **Lineup fit** (Projection, spec 051) | Nights a player would sit because the lineup is full: hatched in his week strip (`.wk i.s`, from a day's `sit`), and `2/3` after the strip (`.pj-fit`: plays 2 of his team's 3 games left). The key (behind ⓘ) reads "lineup full, he sits · 2/3 = plays 2 of 3". In Show stats the games column reads `2/3`. |
| **Compare sheet** (Overview) | Opens from any leaderboard row (desktop: tap the row; phone: expand it, then **Compare with you →**). Bottom sheet on phone, centred on desktop. Team A and team B pickers (A defaults to you), quick ranges Season / Last 4 / This week, and any Wk from / to. Tally: A's wins and B's wins in 40 px sans with ties (only when there are some) and the week range between. Table: category, A, B, weekly averages to one decimal. Replaces the Head-to-Head page; its old URLs redirect to the Overview. |
| **Landing** (logged out, `/`) | Two columns on desktop, stacked on phone: accent condensed eyebrow, 28/34 px headline, Log in with Yahoo (primary) and Try the demo, a mono "read-only" line. Beside it, a real slice of the demo Waiver Wire (top 5 skaters, last 30 days, G + A + PPP, shaded) that links to `/demo/waiver`. Below, three `.feature` cards (Leaderboard, Waiver Wire, Projection), each linking to its demo page. |
| **League picker** (signed in, `/`) | A grid panel listing this season's leagues as `.league-row`s: name (sans 600 15 px), then a mono meta line `12 teams · week 9 · H2H` (em dash when Yahoo leaves a value out). Selected row = `--accent-soft` fill, "✓ Selected" in accent condensed caps and an **Open →** primary button to `/overview`; other rows get a secondary **Select**, which saves the league and goes to `/overview`. A single league gets a primary **Open →**. No leagues = panel with a sentence, **Log out and switch account** and **Try the demo**. The app bar's league chip links back here (signed in only). |
| **Info toggle** | `info_btn(label)` in `_components.html`: a 28 px round ⓘ button that flips Alpine `info` in the caller's `x-data`. Page intros use `.page-info` under the title; panel keys use `.grid-info` under the status bar. |
| **Notice** | `.notice`: `--accent-soft` panel with an accent border and a × to dismiss (Alpine). Used for "You have been logged out." |
| **Empty / loading** | Empty: plain sentence in `--muted` inside the grid panel. Loading: a run of accent blocks steps along a 3 px bar at the top of the window while a page or an htmx panel loads (`.nav-progress`, toggled by `is-loading` on `<html>` from base.html). A panel that loads after the page shows `skeleton(title, rows)` from `_components.html`: the card bar, a mono status line (a braille spinner `.mo-spin` that motion.js turns, "loading <title>", and a 10-block bar lit in a travelling run), then grey `.skel` rows. See "Motion". |

## Motion

Picked by the owner on 2026-12-05 from live mockups (https://claude.ai/artifact/CXLdvHCLRShvYVyjh5rYVq).
Motion explains a change: entrances run on first load only; a filter change moves what changed
instead of replaying the entrance. CSS is the "motion" block in `app.css`; the little JS is
`web/static/motion.js`, loaded un-deferred at the end of `<body>` so first-load classes are on
before the first paint.

| Piece | Spec |
|---|---|
| **Deal** | On first load, and when a panel first replaces a skeleton or an empty prompt, up to 6 visible `.grid-panel`s drop in like dealt cards (10 px + a −0.5° tilt, 300 ms, 70 ms apart), then their first 8 rows fade up 28 ms apart (`.mo-deal`, `.mo-row`). Never on a filter change. |
| **Presses** | Chips, segments and the Week impact toggle scale to .95 while pressed; buttons, pager and stepper buttons sink 1 px. 80 ms. |
| **Sheets** | Phone sheets (filters, add/drop) rise with a small overshoot (340 ms, `cubic-bezier(.32,1.3,.5,1)`); the desktop preview card pops in (220 ms); scrims fade (180 ms). They close instantly. |
| **Nav underline** | Desktop: one `.nav-ul` under the current page (links carry `data-nav-page`, the current one `aria-current="page"`) that glides to the tapped page while it loads. |
| **Loading** | Block bar and spinner skeletons, see "Empty / loading". |
| **Frame trace** | As each panel is dealt, its card frame draws itself in 28 steps (700 ms) as an SVG rect over the hidden border, then the real border comes back. No blink. |
| **Dither develop** | Shaded cells step through dot, checker and dense dither in their own shade (70 ms each) and land on the usual solid fill. After each row fades up on first load (`.mo-dith`) and after a re-rank (`.mo-reshade`). |
| **Scan line** | When a table repaints with different rows (Leaderboard week, Waiver page, Projection team), an accent line with a soft trail sweeps down each panel in 650 ms and each row appears as it passes. A re-rank of the same rows slides instead. |
| **Draw-ins** | Charts draw themselves once, the first time they are on screen (`.mo-in` on the block, paused by `.mo-wait` until an IntersectionObserver sees it, removed after 2.6 s so nothing replays). Meters fill in 12 steps. You card: percentile fill grows and the dot slides out from the 50 line; Projection's week chance bar fills and its number counts up in step (`data-count`); all-play boxes stack up week by week. Projection: category tiles flip face-up (32 ms apart), targets pulse once; likely-gap bands grow out of the centre line and dots slide to the margin. My season: the rank line draws (1 s), weekly dots pop on, the latest week pings twice; heat-grid cells shade in a week-column at a time. Waiver Wire: week-strip boxes pop on left to right, row after row. Stagger indexes (`--mo-k`, `--mo-j`) are set in the templates. |
| **The working** | Opening a Projection row's working types it out: the player lines top to bottom, then the sum left to right (`clip-path` steps). Every time it opens. |
| **Number roll** | A number that changes across an htmx swap rolls like an odometer from old to new, rightmost digit first (560 ms): Waiver count and "No." box, the add/drop preview's week chance, deltas and category totals, Projection's scoreboard, week chance and Win % when you switch team. Name an element with `data-roll="name"` (unique within its swap target) to opt in; `data-bump` also pops it once. The element gets its plain text back afterwards. |
| **Rows slide** | On a Waiver Wire filter change, rows still on the page slide from their old place to their new one (FLIP, 320 ms, keyed by `data-key`), new rows fade in, and shaded cells dither into their new shade. |
| **Moves stamp** | When Week impact is switched on, its icons stamp into the cells one after another (70 ms apart, first 12) and the legend fades in. |
| **Reduced motion** | `prefers-reduced-motion: reduce` sets every animation and transition to 0 s, so things land on their end state; the loading bar is a plain static line and the JS adds nothing. |

Rules: animate only transform, opacity and clip; stagger at most 8 rows; no 3D on long lists;
presses ≤ 120 ms, sheets ≤ 340 ms, draw-ins ≤ 600 ms; nothing blocks input.

### Launch screen

When the app is opened with no window of it already open (home-screen launch or a fresh tab)
and the server hasn't answered within 450 ms (a cold start), a launch screen fills the window:
the app icon in the middle on the app background with the grain, and under it the skeleton's
status line, "⠋ starting up" with the braille spinner and the 10-block bar. It is fully drawn
from its first frame (no fade, text never hidden while the font loads), because Android keeps
its own splash over the app until the page's first visible paint. Add `?launch-preview` to
any page to see it for 4 s without a cold start. It follows
the system light/dark setting and uses no hockey words, so it carries over to other sports.
File: `web/static/launch.html` (self-contained; shown by `web/static/sw.js`).

## Wiring

Decided with the owner on 2026-11-05: built Tailwind, self-hosted fonts, follow the system theme.

- **Sources:** `web/styles/` holds `app.css` (tokens + component classes such as `.pos`, `.chip`,
  `.seg`, `.dt`, `.s1`–`.s4`, `.tag`), `tailwind.config.js` (colours and font families point at
  the tokens, e.g. `bg-panel`, `text-muted`, `font-cond`) and `package.json`.
- **Output:** `npm run build` writes `web/static/app.css`, which is committed. `base.html` links
  it with a content-hash `?v=` so browsers pick up changes. See `RUNNING.md`.
- **Theme:** dark by default, light under `prefers-color-scheme: light`, on every page since the
  landing page and league picker were redesigned (2026-12-02). A page can still pin one by
  overriding `{% block theme_attr %}` with `data-theme="light"` or `"dark"`.
- **Shading:** `analysis.waiver_ranking.shade_levels` returns a 0–4 level per cell, computed across
  the whole ranked pool (not the page) so shades don't shift when paging; templates add `s{level}`.
- **Order:** redesign page by page, Waiver Wire first (done); check live and `/demo/*` for each.
  Shared pieces are Jinja macros in `web/templates/_components.html` (`pos_chips`, `card_bar`).
- **Dynamic class names** (`pchip-{{ pos }}`, `s{{ level }}`) must be in the `safelist` in
  `tailwind.config.js`, or the build drops them.

## Open questions

- Watchlist tab and the 7-day rank change column appear in mockups but need new data; treat as
  future work, not part of the redesign.
- The week strip is specified but not built yet (needs specs 047–049).
