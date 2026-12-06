"""Waiver Wire "Next week" period: projected pace x each player's games next week."""

from __future__ import annotations

import re
from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd

from tests.test_waiver import (  # noqa: F401  (fixtures are used by name)
    _insert_session,
    _make_lastmonth_pool,
    _make_season_pool,
    _make_stat_categories,
    _no_live_week_lookup,
    _slates_for,
    ctx,
)


def _next_week_demo(client, slates: dict):
    season_pool = _make_season_pool(3)
    season_pool.loc[1, "team_abbr"] = "EDM"
    season_pool.loc[2, "team_abbr"] = "XXX"
    lm_pool = pd.DataFrame([
        # 10 goals in 10 games, 2 games next week -> 2.0
        {"player_key": "nhl.p.0", "games_played": 10, "Goals": 10.0, "Assists": 0.0},
        # 6 goals in 10 games, 4 games next week -> 2.4 (ranks first)
        {"player_key": "nhl.p.1", "games_played": 10, "Goals": 6.0, "Assists": 0.0},
        # team not on next week's schedule -> dash, ranked last
        {"player_key": "nhl.p.2", "games_played": 10, "Goals": 9.0, "Assists": 0.0},
    ])
    with (
        patch("data.demo.load_season_pool", return_value=season_pool),
        patch("data.demo.load_lastmonth_pool", return_value=lm_pool),
        patch("data.demo.load_week_slates", return_value=_slates_for({"TOR": 1, "EDM": 1})),
        patch("data.demo.load_next_week_slate",
              return_value=(slates["full"], date(2026, 3, 23), date(2026, 3, 29))),
        patch("data.demo.get_stat_categories", return_value=_make_stat_categories()),
    ):
        return client.post(
            "/demo/api/waiver/players",
            data={"stats": ["Goals"], "period": "Next week", "page": "0"},
        )


def test_demo_next_week_projects_pace_over_next_weeks_games(ctx):
    """Next week uses next week's schedule, not the games left this week."""
    _, client = ctx
    response = _next_week_demo(client, _slates_for({"TOR": 2, "EDM": 4}))

    body = response.text
    assert response.status_code == 200
    assert "Projected next week" in body
    assert body.index("Player 1") < body.index("Player 0") < body.index("Player 2")
    assert ">2.4</td>" in body
    assert ">2.0</td>" in body
    # Phone line counts next week's games, not games "left".
    assert "4 games" in body
    assert "today" not in body.split('class="wk-key"')[1].split("</span></span>")[0]


def test_live_next_week_asks_for_the_following_weeks_dates(ctx):
    """Live: the scoreboard is read for current week + 1, and its dates feed the schedule."""
    conn, client = ctx
    _insert_session(conn)
    slates = _slates_for({"TOR": 3})
    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=_make_season_pool(3)),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.cache.is_lastmonth_stale", return_value=True),
        patch("web.routes.waiver.cache.upsert_lastmonth_cache"),
        patch("web.routes.waiver.fetch_lastmonth_batch", return_value=_make_lastmonth_pool(3)),
        patch("web.routes.waiver.outlook_data.live_season_stats", return_value={}),
        patch("web.routes.waiver.get_league_settings",
              return_value={"current_week": 14, "start_week": 1, "end_week": 25}),
        patch("web.routes.waiver.get_current_matchup",
              return_value={"week_start": "2026-03-30", "week_end": "2026-04-05", "matchups": []}) as sb,
        patch("web.routes.waiver.get_week_slates", return_value=slates) as sched,
    ):
        for _ in range(2):
            response = client.post(
                "/api/waiver/players",
                data={"stats": ["Goals"], "period": "Next week", "page": "0"},
                cookies={"session_id": "sid-test"},
            )
            assert response.status_code == 200

    assert "Projected next week" in response.text
    sb.assert_called_once()  # cached for the day
    assert sb.call_args.args[2] == 15
    assert sched.call_args.args == (date(2026, 3, 30), date(2026, 4, 5))


def test_live_next_week_at_season_end_says_so(ctx):
    """In the last week there is no next week: no scoreboard call, a note, last-30 stats."""
    conn, client = ctx
    _insert_session(conn)
    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=_make_season_pool(3)),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.cache.is_lastmonth_stale", return_value=True),
        patch("web.routes.waiver.cache.upsert_lastmonth_cache"),
        patch("web.routes.waiver.fetch_lastmonth_batch", return_value=_make_lastmonth_pool(3)),
        patch("web.routes.waiver.outlook_data.live_season_stats", return_value={}),
        patch("web.routes.waiver.get_league_settings",
              return_value={"current_week": 25, "start_week": 1, "end_week": 25}),
        patch("web.routes.waiver.get_current_matchup") as sb,
    ):
        response = client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": "Next week", "page": "0"},
            cookies={"session_id": "sid-test"},
        )

    assert response.status_code == 200
    assert "no next week in this season" in response.text
    assert "Can&#39;t project" not in response.text
    sb.assert_not_called()


def test_waiver_shell_offers_next_week_and_honours_the_link(ctx):
    _, client = ctx
    response = client.get("/demo/waiver?stats=Goals&period=Next+week")
    assert response.status_code == 200
    assert 'value="Next week"' in response.text
    assert re.search(r'value="Next week" class="sr-only peer"\s+checked', response.text)
