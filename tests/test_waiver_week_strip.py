"""
Waiver Wire week strip: one lettered box per day of the fantasy week (game, off-night,
past, today), on phone rows and as a desktop Week column, from the same NHL slate as
GR/OFF. Demo routes and pure functions only, no network.
"""

from __future__ import annotations

import re
from datetime import date

from fastapi.testclient import TestClient

from analysis.off_nights import week_strip
from data import demo
from web.main import app

client = TestClient(app)


def test_week_strip_marks_games_off_nights_past_and_today():
    slate = {"2026-01-05": ["SJS", "TOR"], "2026-01-07": ["SJS"], "2026-01-10": ["TOR"]}
    days = week_strip("SJS", slate, ["2026-01-07"], date(2026, 1, 5), date(2026, 1, 11), date(2026, 1, 7))
    assert [d["letter"] for d in days] == list("MTWTFSS")
    assert [d["game"] for d in days] == [True, False, True, False, False, False, False]
    assert [d["off"] for d in days] == [False, False, True, False, False, False, False]
    assert [d["past"] for d in days] == [True, True, False, False, False, False, False]
    assert [d["today"] for d in days] == [False, False, True, False, False, False, False]


def _post(**extra):
    data = {"stats": ["Goals", "Hits"], "period": "Rest of week", "positions": ["All"], **extra}
    resp = client.post("/demo/api/waiver/players", data=data)
    assert resp.status_code == 200
    return resp.text


def test_every_row_gets_a_strip_on_phone_and_desktop():
    body = _post()
    strips = re.findall(r'data-testid="week-strip"', body)
    # 25 rows a page, each with a desktop and a phone strip
    rows = body.count('<div class="pg-row pv-tap"')
    assert rows > 0 and len(strips) == 2 * rows
    assert ">Week</th>" in body
    assert "> today</span>" in body  # legend


def test_strip_shows_today_and_says_who_plays_today():
    body = _post()
    first = re.search(r'<span class="wk[^"]*" role="img" data-testid="week-strip"[^>]*>(.*?)</span>', body, re.S)
    boxes = re.findall(r"<i[^>]*>", first.group(1))
    assert len(boxes) == (demo.DEMO_WEEK[1] - demo.DEMO_WEEK[0]).days + 1
    assert sum(" t" in b for b in boxes) == 1
    # someone in the demo plays on the demo "today", and is labelled for screen readers
    assert re.search(r'class="wk wk-today"[^>]*aria-label="\d+ games? this week, plays today"', body)


def test_strip_works_in_every_period():
    for period in ("Season", "Last 30 days"):
        assert 'data-testid="week-strip"' in _post(period=period)
