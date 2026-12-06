"""Projection roster opens on the players to act on (declutter audit, 2026-12-06).

Your roster shows players to activate, who'd sit a night, are day-to-day or are ruled
out in a lineup slot; "Show all N players" adds the rest. "Show stats" swaps in the
per-player projections. The opponent's roster always shows everyone.
"""

import re

from fastapi.testclient import TestClient

from data import demo as demo_module
from web.main import app

client = TestClient(app)


def _page() -> str:
    return client.get("/demo/projection/matchup", params={"team_key": demo_module.get_my_team_key()}).text


def _rows(panel: str) -> list[str]:
    return re.findall(r'<div class="pj-pr[^"]*" data-player="[^"]+"[^>]*>', panel)


def test_my_roster_hides_players_with_nothing_to_act_on():
    body = _page()
    mine = body[body.index('data-team="me"'):body.index('data-team="opp"')]
    rows = _rows(mine)
    hidden = [r for r in rows if 'x-show="all"' in r]
    assert rows and hidden and len(hidden) < len(rows)
    assert f"Show all {len(rows)} players" in mine
    # McBain: healthy in IR+, so he's shown with Activate.
    assert 'data-testid="activate"' in mine


def test_opponent_roster_shows_everyone_and_both_have_stats_toggle():
    body = _page()
    opp = body[body.index('data-team="opp"'):]
    assert not any('x-show="all"' in r for r in _rows(opp))
    assert body.count('data-testid="roster-stats"') >= 2
    assert 'data-row="totals"' in body  # inside the stats view
