"""
Loading feedback and the roomier phone Overview grid: the page-wide loading bar,
skeleton panels where a panel loads after the page, and two-line phone cells on the
Overview when there are 11+ categories. Demo routes only, no network.
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)


def test_every_page_has_the_loading_bar():
    for url in ("/demo/overview", "/demo/waiver", "/demo/projection"):
        page = client.get(url).text
        assert 'class="nav-progress"' in page, url
        assert "htmx:beforeRequest" in page, url


def test_projection_shows_skeletons_until_the_matchup_loads():
    page = client.get("/demo/projection").text
    assert page.count('data-testid="skeleton"') == 2
    assert 'aria-busy="true"' in page


def test_waiver_shows_a_skeleton_only_when_it_loads_a_table_straight_away():
    # Opens ranked on your weak categories, so it loads straight away.
    assert 'data-testid="skeleton"' in client.get("/demo/waiver").text
    assert 'data-testid="skeleton"' not in client.get("/demo/waiver?period=Season").text
    page = client.get("/demo/waiver?stats=Goals&period=Rest%20of%20week").text
    assert 'data-testid="skeleton"' in page


def test_overview_phone_grid_wraps_many_categories_onto_two_lines():
    for url in ("/demo/overview", "/demo/overview?view=week"):
        page = client.get(url).text
        m = re.search(r'class="md:hidden lb-ph pg-wrap" style="--n: (\d+); --cols: (\d+)"', page)
        assert m, url
        n, cols = int(m.group(1)), int(m.group(2))
        assert n >= 11 and cols == (n + 1) // 2
