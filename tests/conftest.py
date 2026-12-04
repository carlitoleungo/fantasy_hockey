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
