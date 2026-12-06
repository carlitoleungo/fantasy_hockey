"""
Waiver Wire OFF column (spec 049): how many of a player's remaining games this
week land on off-nights, when fewer than half the NHL plays.
"""

from __future__ import annotations

import re
from unittest.mock import MagicMock, patch

import pandas as pd
import requests

from tests.test_waiver import (  # noqa: F401  (fixtures and builders)
    _insert_session,
    _make_matchup_dict,
    _make_season_pool,
    _make_stat_categories,
    ctx,
)

FILLER = [f"F{i:02d}" for i in range(28)]
# Matchup week 2026-03-23..29. 32 teams. Mon and Wed are off-nights (6 and 4
# teams); Tue and Thu are busy (30 teams). TOR plays Mon, Tue, Wed; EDM plays
# Tue and Thu only.
SLATE = {
    "2026-03-23": ["TOR", "F00", "F01", "F02", "F03", "F04"],
    "2026-03-24": sorted(["TOR", "EDM"] + FILLER),
    "2026-03-25": ["TOR", "F05", "F06", "F07"],
    "2026-03-26": sorted(["EDM", "BOS"] + FILLER),
}
SLATES = {"full": SLATE, "remaining": SLATE}


def _pool() -> pd.DataFrame:
    pool = _make_season_pool(3)
    pool.loc[1, "team_abbr"] = "EDM"
    pool.loc[2, "team_abbr"] = "XXX"  # team unknown to the schedule
    return pool


def _post(client, slates=SLATES, period="Season", **extra):
    patches = [
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.11111"),
        patch("web.routes.waiver.get_stat_categories", return_value=_make_stat_categories()),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=_pool()),
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.get_league_settings",
              return_value={"current_week": 14, "start_week": 1, "end_week": 25}),
        patch("web.routes.waiver.get_current_matchup", return_value=_make_matchup_dict()),
        patch("web.routes.waiver.get_week_slates", **extra) if extra
        else patch("web.routes.waiver.get_week_slates", return_value=slates),
    ]
    for p in patches:
        p.start()
    try:
        return client.post(
            "/api/waiver/players",
            data={"stats": ["Goals"], "period": period, "page": "0"},
            cookies={"session_id": "sid-test"},
        )
    finally:
        for p in patches:
            p.stop()


def _row(body: str, name: str) -> str:
    return re.search(rf"<tr[^>]*>(?:(?!</tr>).)*{name}(?:(?!</tr>).)*</tr>", body, re.S).group(0)


def _cells(row_html: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S)]


def test_off_column_counts_remaining_games_on_off_nights(ctx):
    conn, client = ctx
    _insert_session(conn)

    body = _post(client).text

    assert ">OFF</th>" not in body  # off-nights show in the strip, the count turns accent
    tor, edm = _row(body, "Player 0"), _row(body, "Player 1")
    assert re.search(r'class="wv-gr off-hit" title="Games left this week, 2 on off-nights">3<', tor)  # Mon, Wed
    assert re.search(r'class="wv-gr" title="Games left this week">2<', edm)  # busy nights only
    assert '<i class="g o' in body  # off-night games marked in the week strip


def test_off_column_shows_in_last_30_days_too(ctx):
    conn, client = ctx
    _insert_session(conn)
    with (
        patch("web.routes.waiver.cache.is_lastmonth_stale", return_value=True),
        patch("web.routes.waiver.fetch_lastmonth_batch", return_value=pd.DataFrame()),
    ):
        body = _post(client, period="Last 30 days").text
    assert "off-hit" in body


def test_schedule_failure_renders_dashes_not_500(ctx):
    conn, client = ctx
    _insert_session(conn)

    response = _post(client, side_effect=requests.ConnectionError("NHL down"))

    assert response.status_code == 200
    assert ">OFF</th>" not in response.text  # no schedule: no GR or OFF columns
    assert "<table" in response.text


def test_off_season_empty_slate_still_renders(ctx):
    conn, client = ctx
    _insert_session(conn)

    response = _post(client, slates={"full": {}, "remaining": {}})

    assert response.status_code == 200
    assert re.search(r'class="wv-gr" title="Games left this week">0<', _row(response.text, "Player 0"))


def test_demo_off_column_uses_the_demo_slate(ctx):
    _, client = ctx
    response = client.post(
        "/demo/api/waiver/players",
        data={"stats": ["Goals"], "period": "Last 30 days", "page": "0"},
    )
    assert response.status_code == 200
    assert ">Week</th>" in response.text and 'class="g o' in response.text


def test_live_pool_without_games_played_takes_season_rows_from_shared_cache(ctx):
    """Yahoo's league player list has no games played, so the Waiver route asks the shared
    season cache for the pool's skaters; without that it had no pace and no marks."""
    conn, client = ctx
    _insert_session(conn)
    with patch("web.routes.waiver.outlook_data.live_season_stats", return_value={}) as season, \
         patch("web.routes.waiver.outlook_data.live_prev_stats", return_value={}):
        r = _post(client)
    assert r.status_code == 200
    season.assert_called_once()
    assert set(season.call_args[0][1]) == {"nhl.p.0", "nhl.p.1", "nhl.p.2"}
