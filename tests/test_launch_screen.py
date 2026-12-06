"""Launch screen: a service worker shows a cached loader while the server cold-starts."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)


def _sw() -> str:
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["cache-control"] == "no-cache"
    return response.text


def test_worker_is_served_from_root_with_a_content_version():
    body = _sw()
    assert "__VERSION__" not in body
    assert re.search(r'const VERSION = "[0-9a-f]{12}"', body)


def test_worker_caches_only_the_launch_screen_and_its_assets():
    assets = re.search(r"const ASSETS = \[(.*?)\];", _sw()).group(1)
    urls = re.findall(r'"([^"]+)"', assets) + (["/static/launch.html"] if "SHELL" in assets else [])
    assert set(urls) == {
        "/static/launch.html",
        "/static/icons/icon-192.png",
        "/static/fonts/dm-mono-latin-400-normal.woff2",
    }
    for url in urls:
        assert client.get(url).status_code == 200, url


def test_worker_leaves_sign_in_and_non_page_requests_alone():
    body = _sw()
    assert 'req.mode !== "navigate"' in body
    assert 'req.method !== "GET"' in body
    assert '"/auth/"' in body


def test_launch_screen_needs_nothing_it_has_not_cached():
    html = client.get("/static/launch.html").text
    refs = set(re.findall(r'(?:src|href)="([^"]+)"', html)) | set(re.findall(r'url\("([^"]+)"\)', html))
    assert refs <= {"/static/icons/icon-192.png", "/static/fonts/dm-mono-latin-400-normal.woff2"}
    assert "<link" not in html  # no stylesheet: everything is inline
    assert "location.replace" in html


@pytest.mark.parametrize("path", ["/", "/demo/overview", "/demo/waiver", "/demo/projection"])
def test_pages_register_the_worker(path):
    assert 'navigator.serviceWorker.register("/sw.js")' in client.get(path).text
