"""Waiver Wire links can preselect categories and period (Projection's Find pickups)."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)


def test_query_preselects_stats_and_period_and_loads_the_table():
    body = client.get("/demo/waiver?period=Rest+of+week&stats=Hits&stats=Blocks&stats=Nope").text
    assert re.search(r'value="Hits" data-group="P" class="sr-only peer" checked', body)
    assert re.search(r'value="Blocks" data-group="P" class="sr-only peer" checked', body)
    assert 'value="Nope"' not in body
    assert re.search(r'value="Rest of week" class="sr-only peer"\s*checked', body)
    assert 'hx-trigger="change, load"' in body


def test_plain_page_opens_ranked_on_your_weak_categories_rest_of_week():
    body = client.get("/demo/waiver").text
    fs = body.split('name="stats"', 1)[1].split("</fieldset>")[0]
    assert 'class="sr-only peer" checked' in fs
    assert re.search(r'value="Rest of week" class="sr-only peer"\s*checked', body)
    assert 'hx-trigger="change, load"' in body


def test_page_with_only_a_period_selects_nothing_and_waits_for_a_change():
    body = client.get("/demo/waiver?period=Season").text
    assert 'class="sr-only peer" checked' not in body.split('name="stats"', 1)[1].split("</fieldset>")[0]
    assert re.search(r'value="Season" class="sr-only peer"\s*checked', body)
    assert 'hx-trigger="change"' in body
