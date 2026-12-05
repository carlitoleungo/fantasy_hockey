"""
Motion (docs/design-system.md "Motion"): the motion script on every page, the nav marks
for the gliding underline, and the reduced-motion switch-off. Demo routes only, no network.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from web.main import app

client = TestClient(app)
PAGES = ("/demo/overview", "/demo/waiver", "/demo/projection")
CSS = (Path(__file__).parents[1] / "web" / "static" / "app.css").read_text()
MOTION_JS = (Path(__file__).parents[1] / "web" / "static" / "motion.js").read_text()


def test_every_page_loads_the_motion_script_after_its_content():
    for url in PAGES:
        page = client.get(url).text
        m = re.search(r'<script src="(/static/motion\.js\?v=\w+)"></script>', page)
        assert m, url
        # Not deferred and after <main>, so first-load classes go on before the first paint.
        assert page.index("<main") < m.start(), url
        assert client.get(m.group(1)).status_code == 200


def test_nav_marks_the_current_page_for_the_underline():
    page = client.get("/demo/projection").text
    current = re.findall(r'<a href="([^"]+)" data-nav-page aria-current="page"', page)
    assert current == ["/demo/projection"]
    # Log in is not a page link, so the underline never glides to it.
    assert re.search(r'<a href="/auth/login" class=', page)


def test_motion_respects_reduced_motion():
    script = client.get("/static/motion.js").text
    assert "prefers-reduced-motion: reduce" in script
    block = CSS[CSS.index("@media (prefers-reduced-motion:reduce)"):]
    assert "animation-duration:0s!important" in block.replace(" ", "")
    assert "transition-duration:0s!important" in block.replace(" ", "")


def test_motion_keyframes_are_in_the_stylesheet():
    for keyframes in ("mo-blocks", "mo-blk", "mo-deal", "mo-row", "mo-sheet", "mo-dither", "mo-draw"):
        assert f"@keyframes {keyframes}" in CSS, keyframes


def test_dither_ends_on_the_existing_shading():
    # No 100% keyframe: once the steps run out, the cell's own solid shade shows again.
    start = CSS.index("@keyframes mo-dither")
    block = CSS[start:CSS.index("}}", start)]
    assert "100%" not in block and "to{" not in block.replace(" ", "")
    for n in range(1, 5):
        assert f".s{n}{{--mo-h:var(--h{n})}}" in CSS.replace(" ", "")


def test_skeleton_has_a_braille_spinner_and_block_bar():
    page = client.get("/demo/projection").text
    assert '<span class="mo-spin">⠋</span>loading this week' in page
    assert page.count('<i style="--b: 9"></i>') == 2  # one block bar per skeleton
    assert "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏" in MOTION_JS


def test_table_swaps_scan_new_rows_and_slide_reranked_ones():
    assert "slideRows(t, before.rows)" in MOTION_JS and "scan(t)" in MOTION_JS
    assert "@keyframes mo-shade" not in CSS  # the fade gave way to the dither


def test_meters_step_and_the_week_chance_counts_up():
    flat = CSS.replace(" ", "")
    assert ".mo-in.pj-mbari{transform-origin:left;animation:mo-grow.6ssteps(12)both" in flat
    assert ".pj-score" in MOTION_JS and "data-count" in MOTION_JS
    shell = client.get("/demo/projection").text
    url = re.search(r'hx-get="(/demo/projection/matchup\?team_key=[^"]+)"', shell).group(1)
    page = client.get(url.replace("&amp;", "&")).text
    assert re.search(r'data-count="(\d+)"[^>]*>\1%<', page)


def test_draw_ins_get_their_stagger_indexes_from_the_templates():
    overview = client.get("/demo/overview").text
    assert 'class="pct-row" style="--mo-k: 0"' in overview
    assert re.search(r'class="ap-c" style="--mo-k: \d+"', overview)
    assert re.search(r'<i class="l" style="--mo-j: \d+"></i>', overview)

    season = overview  # My season lives on the Overview Season view
    assert 'class="ms-line" pathLength="1"' in season
    assert season.count('class="ms-ring"') == 2  # desktop and phone charts, latest week only
    assert re.search(r'class="ms-hc[^"]*" style="--mo-k: \d+"', season)


def test_projection_bands_grow_from_the_centre_line():
    shell = client.get("/demo/projection").text
    url = re.search(r'hx-get="(/demo/projection/matchup\?team_key=[^"]+)"', shell).group(1)
    page = client.get(url).text
    origins = [int(o) for o in re.findall(r'class="pj-band" style="[^"]*transform-origin: (-?\d+)% 50%"', page)]
    assert origins and all(0 <= o <= 100 for o in origins)
    assert re.search(r'class="pj-tile[^"]*" title="[^"]*" style="--mo-k: \d+"', page)


def test_numbers_that_change_in_place_are_named_for_the_roll():
    shell = client.get("/demo/projection").text
    url = re.search(r'hx-get="(/demo/projection/matchup\?team_key=[^"]+)"', shell).group(1)
    page = client.get(url).text
    for name in ("pj-me-count", "pj-opp-count", "pj-pct-count", "pj-win-count-0"):
        assert f'data-roll="{name}"' in page, name


def test_waiver_rows_carry_their_player_key_for_the_slide():
    page = client.get("/demo/waiver?stats=Goals&stats=Hits").text
    m = re.search(r'hx-post="([^"]+)"', page)
    table = client.post(m.group(1), data={"stats": ["Goals", "Hits"], "period": "Season", "page": "0"}).text
    keys = re.findall(r'<tr class="pv-tap" data-key="([^"]+)"', table)
    phone = re.findall(r'class="pg-row pv-tap" data-key="([^"]+)"', table)
    assert keys and keys == phone
    assert 'data-roll="wv-total"' in table and 'data-roll="wv-no" class="card-bar-no"' in table
