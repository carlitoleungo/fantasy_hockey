"""Phone tab bar (declutter D1, 2026-12-06): Overview, Waiver, Projection at the
bottom of every signed-in and demo page; no hamburger menu; safe-area aware."""

import re

from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)


def _tabbar(html: str) -> str:
    return html.split('data-testid="tabbar"', 1)[1].split("</nav>", 1)[0]


def test_demo_pages_have_a_tab_bar_marking_the_current_page():
    for url, here in (("/demo/overview", "Overview"), ("/demo/waiver", "Waiver"), ("/demo/projection", "Projection")):
        body = client.get(url).text
        bar = _tabbar(body)
        assert re.findall(r'<a href="([^"]+)"', bar) == ["/demo/overview", "/demo/waiver", "/demo/projection"]
        assert re.search(rf'aria-current="page"><svg[^>]*>.*?</svg><span>{here}</span>', bar, re.S)
        assert 'aria-label="Menu"' not in body
        assert "has-tabbar" in body and "viewport-fit=cover" in body


def test_logged_out_landing_has_no_tab_bar():
    body = client.get("/").text
    assert 'data-testid="tabbar"' not in body
    assert "has-tabbar" not in body
