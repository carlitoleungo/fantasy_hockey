"""Fixtures applied to every test module."""

import os

# Tests never touch a real database: a DATABASE_URL in the shell or in .env (which
# web/main.py loads, but never over a variable that's already set) would point the
# session DB and the cache at it. The Postgres tests opt in with TEST_DATABASE_URL.
os.environ["DATABASE_URL"] = ""

from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def _no_live_my_team_lookup():
    """Route tests never reach Yahoo for the user's own team: default to "no team"
    and start each test with an empty memo. Tests that need a team patch
    web.routes.common.get_my_team_keys themselves (an inner patch wins)."""
    from web.routes import common

    common._my_team_keys.clear()
    with patch("web.routes.common.get_my_team_keys", return_value={}):
        yield
    common._my_team_keys.clear()


@pytest.fixture(autouse=True)
def _empty_stat_category_memo():
    """Each test sees a cold stat-category memo (data/client.py)."""
    from data import client

    client._categories_memo.clear()
    yield
    client._categories_memo.clear()


@pytest.fixture(autouse=True)
def _empty_schedule_memo():
    """Each test sees a cold NHL schedule memo (data/schedule.py)."""
    from data import schedule

    schedule._schedule_memo.clear()
    yield
    schedule._schedule_memo.clear()


@pytest.fixture(autouse=True)
def _no_goalie_schedule_calls(request, monkeypatch):
    """Route tests mock get_remaining_games but not the goalie schedule context;
    stub it so no test reaches the NHL API (goalies then project the old way).
    Tests of the function itself opt out with @pytest.mark.real_goalie_schedule."""
    if request.node.get_closest_marker("real_goalie_schedule"):
        return
    from data import schedule

    monkeypatch.setattr(schedule, "get_goalie_schedule_context", lambda *a, **k: ({}, {}))
    # Same for the daily lineup fit's nights: none, so live route tests count every game.
    monkeypatch.setattr(schedule, "get_lineup_nights", lambda *a, **k: {})
    # And the Projection roster's week strips: no slate, so no strips.
    monkeypatch.setattr(schedule, "get_week_slate", lambda *a, **k: {})


def pytest_configure(config):
    config.addinivalue_line("markers", "real_goalie_schedule: use the real get_goalie_schedule_context")
