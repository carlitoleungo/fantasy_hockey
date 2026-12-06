"""
Phone filters on the Waiver Wire: below md the filter form folds into a summary bar
that opens it as a bottom sheet. One form serves both layouts, so htmx still posts
a single set of inputs. Reads the committed demo snapshot; no network.
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)


def _page() -> str:
    resp = client.get("/demo/waiver")
    assert resp.status_code == 200
    return resp.text


def test_summary_bar_opens_the_filter_form():
    body = _page()
    assert 'data-testid="waiver-filter-summary"' in body
    assert 'aria-controls="waiver-filters"' in body
    # the bar is phone-only; the form stays inline from md up
    assert re.search(r'class="wf-sum md:hidden"', body)
    assert 'class="wf-sheet md:flex' in body
    assert 'x-data="waiverFilters(\'P\')"' in body
    assert 'Alpine.data("waiverFilters"' in body


def test_sheet_has_done_button_and_one_form():
    body = _page()
    assert body.count('<form id="waiver-filters"') == 1
    assert 'class="wf-done"' in body
    # the sheet's header and the summary bar post nothing to htmx
    head = body.split('class="wf-head')[1].split("</div>")[0]
    assert "<input" not in head
    summary = body.split('data-testid="waiver-filter-summary"')[1].split("</button>")[0]
    assert "<input" not in summary


def test_summary_defaults_match_the_form():
    body = _page()
    # server-rendered fallback text matches the form's defaults.
    # Opens on your weak categories, rest of week (demo: the demo team's): skaters
    # first, so the summary lists only the skater ones; the goalie ones (W, SV) stay
    # picked under Goalies.
    assert "Skaters · Rest of week" in body
    summary = body.split('data-testid="waiver-filter-summary"')[1].split("</button>")[0]
    assert "'Pick categories to rank on'\">PPP · SOG · BLK</span>" in summary
    assert re.search(r'name="positions" value="All"[^>]*checked', body)
    assert re.search(r'name="period" value="Rest of week"[^>]*\n?\s*checked', body)
