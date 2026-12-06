"""The app is installable from Chrome (PWA manifest + icons) and has an icon everywhere."""

from __future__ import annotations

import re
import struct

import pytest
from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)


def _png_size(content: bytes) -> tuple[int, int]:
    assert content[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", content[16:24])


@pytest.mark.parametrize("path", ["/", "/demo/overview", "/demo/waiver", "/demo/projection"])
def test_pages_link_manifest_and_icons(path):
    body = client.get(path).text
    assert '<link rel="manifest" href="/static/manifest.webmanifest">' in body
    assert 'rel="apple-touch-icon"' in body
    assert 'rel="icon"' in body
    assert body.count('name="theme-color"') == 2


def test_manifest_meets_chrome_install_criteria():
    response = client.get("/static/manifest.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/manifest+json")
    manifest = response.json()
    assert manifest["name"] and manifest["short_name"]
    assert manifest["start_url"] == "/"
    assert manifest["display"] in {"standalone", "fullscreen", "minimal-ui"}
    sizes = {(icon["sizes"], icon.get("purpose", "any")) for icon in manifest["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes


def test_every_icon_is_served_at_its_declared_size():
    manifest = client.get("/static/manifest.webmanifest").json()
    for icon in manifest["icons"]:
        response = client.get(icon["src"])
        assert response.status_code == 200, icon["src"]
        width, height = _png_size(response.content)
        assert f"{width}x{height}" == icon["sizes"], icon["src"]


def test_head_icons_are_served():
    body = client.get("/demo/overview").text
    hrefs = re.findall(r'<link rel="(?:icon|apple-touch-icon)" href="([^"]+)"', body)
    assert len(hrefs) == 2
    for href in hrefs:
        assert client.get(href).status_code == 200, href
    assert _png_size(client.get("/static/icons/apple-touch-icon.png").content) == (180, 180)


def test_root_favicon():
    response = client.get("/favicon.ico")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/x-icon"
