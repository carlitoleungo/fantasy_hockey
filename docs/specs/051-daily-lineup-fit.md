# 051 · Daily lineup fit

Status: built 2026-12-05.

## Why

Yahoo lineups in the owner's league are daily: set any time until each player's game
starts (Carlin, 2026-12-05). On a busy night with more of my players playing than active
slots, some sit and score nothing. Projection counted every healthy player for every
team game, so crowded rosters were over-projected, and the move planner couldn't show
that a drop frees nights for someone else.

## What

- **Slots:** the league's starting roster positions (C, LW, RW, D, G, and any Util / F / W)
  from the `/settings` call Projection already makes (`roster_positions`). Bench, IR,
  IR+, IL, IL+ and NA don't start. No new Yahoo calls.
- **Each night** still to play, the players whose teams play fill the slots best projected
  value first (`analysis/lineup.py`). Value: skaters, the sum of their per-game projected
  pace over the counting categories, each scaled by the roster's average; goalies, their
  start share. A player already seated can move to another eligible slot to make room
  (augmenting path), so the result is the best lineup the slots allow. It assumes the
  manager sets the lineup well.
- **Projection counts only lineup games:** `project_team_stats(lineup=…)` and
  `win_sim.simulate_team(lineup=…)`, for both teams, the add/drop preview, the move planner
  (this week and next) and the Waiver move icons. A count never exceeds the team's games.
- **Shown:** Projection's GR column (and "N left" on phones) is games he'd play, with a
  hatched "1 sit" tag when the lineup is full on some of his nights. The planner's week
  strips hatch those nights.
- Without slots (Yahoo leaves them out) or without the night-by-night schedule (NHL API
  down), everything counts every team game as before.

## Not covered

- Lineups already locked tonight: a game in progress is still treated as open.
- Weekly-lineup leagues: they'd want this off. The owner's league is daily.
- Positions eligible only on some days, and games-played limits.
