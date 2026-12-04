"""Fixtures applied to every test module."""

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
