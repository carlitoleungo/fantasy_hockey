"""Rising players on the Waiver Wire: analysis.rising and the Rising toggle (live + demo)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analysis.rising import rising_players
from db.connection import db_dep
from tests.helpers import insert_session, make_db
from web.main import app

CATS = [
    {"stat_id": "1", "stat_name": "Goals", "abbreviation": "G", "is_enabled": True},
    {"stat_id": "14", "stat_name": "Shots on Goal", "abbreviation": "SOG", "is_enabled": True},
    {"stat_id": "4", "stat_name": "Plus/Minus", "abbreviation": "+/-", "is_enabled": True},
    {"stat_id": "19", "stat_name": "Wins", "abbreviation": "W", "is_enabled": True},
]


def _row(gp, goals, shots, pm=0):
    return {"games_played": gp, "Goals": goals, "Shots on Goal": shots, "Plus/Minus": pm}


def _fixture():
    """Four skaters at 30 games, last 30 days = 10 games.

    rise:   season 0.20 G / 2.0 SOG, last 30 0.40 / 3.0, last season the same 0.30 / 2.6
    luck:   same surge, but last season far lower (outlook says it fades)
    flat:   last 30 equals season
    small:  surge, but only 3 games in the last 30 days
    """
    players = [{"player_key": k, "display_position": "C"} for k in ("rise", "luck", "flat", "small")]
    season = {k: _row(30, 6, 60) for k in ("rise", "luck", "flat", "small")}
    last30 = {"rise": _row(10, 4, 30), "luck": _row(10, 4, 30), "flat": _row(10, 2, 20),
              "small": _row(3, 2, 10)}
    prev = {"rise": _row(82, 25, 213), "luck": _row(82, 2, 60), "flat": _row(82, 16, 164),
            "small": _row(82, 25, 213)}
    return players, season, last30, prev


def test_riser_needs_surge_and_outlook_support():
    players, season, last30, prev = _fixture()
    out = rising_players(players, season, last30, prev, CATS, ["Goals", "Shots on Goal"])
    assert set(out) == {"rise"}
    # Composite: G 0.4/0.2 and SOG 3.0/2.0, each scaled by the pool's season average.
    assert out["rise"]["rise"] == pytest.approx(0.75, abs=0.01)


def test_rise_bar_is_fifteen_percent():
    players, season, last30, prev = _fixture()
    last30["rise"] = _row(10, 2.2, 22)  # +10 %: not enough
    assert "rise" not in rising_players(players, season, last30, prev, CATS, ["Goals", "Shots on Goal"])
    last30["rise"] = _row(10, 2.4, 24)  # +20 %
    assert "rise" in rising_players(players, season, last30, prev, CATS, ["Goals", "Shots on Goal"])


def test_short_season_is_too_early():
    players, season, last30, prev = _fixture()
    season["rise"] = _row(9, 2, 18)
    assert "rise" not in rising_players(players, season, last30, prev, CATS, ["Goals"])


def test_goalies_and_untrendable_categories_never_rise():
    players, season, last30, prev = _fixture()
    players[0]["display_position"] = "G"
    assert rising_players(players, season, last30, prev, CATS, ["Goals"]) == {}
    players[0]["display_position"] = "C"
    # +/- and Wins aren't in the recipe: nothing to rank on.
    assert rising_players(players, season, last30, prev, CATS, ["Plus/Minus", "Wins"]) == {}


def test_no_last30_data_means_no_risers():
    players, season, _, prev = _fixture()
    assert rising_players(players, season, {}, prev, CATS, ["Goals"]) == {}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _no_live_week_lookup():
    """No real Yahoo week lookup in tests (same guard as tests/test_waiver.py)."""
    from web.routes import waiver as waiver_routes

    waiver_routes._week_dates_cache.clear()
    with patch("web.routes.waiver.get_league_settings", side_effect=ValueError("no live week lookup")):
        yield
    waiver_routes._week_dates_cache.clear()


@pytest.fixture
def client():
    conn = make_db()

    def override_db():
        yield conn

    app.dependency_overrides[db_dep] = override_db
    yield conn, TestClient(app, follow_redirects=False)
    app.dependency_overrides.clear()
    conn.close()


def _demo_rows(client, rising: bool, period="Rest of week", stats=("Goals", "Assists", "Points")):
    data = {"stats": list(stats), "period": period, "page": "0"}
    if rising:
        data["rising"] = "1"
    resp = client.post("/demo/api/waiver/players", data=data)
    assert resp.status_code == 200
    return resp.text


def test_demo_rising_keeps_a_subset(client):
    _, c = client
    from data import demo
    from web import outlook as od

    every = _demo_rows(c, False, period="Season")
    risers = _demo_rows(c, True, period="Season")
    assert "· rising" in risers
    s = demo.load_season_pool()
    expected = rising_players(
        s[["player_key", "display_position"]].to_dict("records"), od.season_rows(s),
        od.rows_by_key(demo.load_lastmonth_pool()), od.demo_prev_stats(),
        demo.get_stat_categories(), ["Goals", "Assists", "Points"],
    )
    assert expected, "demo snapshot should have risers"
    names = s.set_index("player_key")["player_name"]
    for key in expected:
        assert names[key] in risers
    # A non-riser that shows without the filter is gone with it.
    others = [n for k, n in names.items() if k not in expected and n in every]
    assert others and others[0] not in risers


def test_demo_rising_is_ignored_for_goalies(client):
    """Rising reads the skater outlook; on Goalies it's hidden and the ranking ignores it."""
    _, c = client
    resp = c.post("/demo/api/waiver/players",
                  data={"stats": ["Wins"], "group": "G", "period": "Season", "rising": "1"})
    assert "on the rise right now" not in resp.text
    assert "· rising" not in resp.text
    assert "<table" in resp.text


def test_waiver_page_has_rising_toggle(client):
    _, c = client
    html = c.get("/demo/waiver").text
    assert 'name="rising"' in html
    assert "Rising" in html


def test_live_rising_adds_recent_pool_and_caches_it(client):
    conn, c = client
    insert_session(conn, "sid-test", None)
    cats = [
        {"stat_id": "1", "stat_name": "Goals", "abbreviation": "G", "is_enabled": True},
    ]
    season_row = {"player_key": "p.season", "player_name": "Season Star", "team_abbr": "TOR",
                  "display_position": "C", "status": "", "Goals": 20.0}
    recent_row = {"player_key": "p.recent", "player_name": "Recent Riser", "team_abbr": "TOR",
                  "display_position": "C", "status": "", "Goals": 6.0}

    def fake_fetch(session, league_key, sort_id, id_to_name, position=None, sort_type="season"):
        return pd.DataFrame([recent_row if sort_type == "lastmonth" else season_row])

    season_stats = {"p.season": {"games_played": 30, "Goals": 20.0},
                    "p.recent": {"games_played": 30, "Goals": 6.0}}
    lastmonth = pd.DataFrame([
        {"player_key": "p.season", "games_played": 10, "Goals": 6.0},
        {"player_key": "p.recent", "games_played": 10, "Goals": 5.0},
    ])
    prev = {"p.season": {"games_played": 82, "Goals": 50.0},
            "p.recent": {"games_played": 82, "Goals": 30.0}}
    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.1"),
        patch("web.routes.waiver.get_stat_categories", return_value=cats),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", side_effect=fake_fetch) as mock_fetch,
        patch("web.routes.waiver.cache.write_player_pool") as mock_write,
        patch("web.routes.waiver.cache.is_lastmonth_stale", return_value=True),
        patch("web.routes.waiver.fetch_lastmonth_batch", return_value=lastmonth),
        patch("web.routes.waiver.cache.upsert_lastmonth_cache"),
        patch("web.routes.waiver.outlook_data.live_season_stats", return_value=season_stats),
        patch("web.routes.waiver.outlook_data.live_prev_stats", return_value=prev),
    ):
        resp = c.post("/api/waiver/players",
                      data={"stats": ["Goals"], "period": "Season", "rising": "1"},
                      cookies={"session_id": "sid-test"})
    assert resp.status_code == 200
    sort_types = [call.kwargs.get("sort_type", "season") for call in mock_fetch.call_args_list]
    assert sort_types == ["season", "lastmonth"]
    assert {call.kwargs.get("sort", "season") for call in mock_write.call_args_list} == {"season", "recent"}
    # The recent-pool player is rising (0.5 G/gm lately vs 0.2 season, last season 0.37);
    # the season star is cooling off, so he's filtered out.
    assert "Recent Riser" in resp.text
    assert "Season Star" not in resp.text


def test_live_without_rising_skips_recent_pool(client):
    conn, c = client
    insert_session(conn, "sid-test", None)
    cats = [{"stat_id": "1", "stat_name": "Goals", "abbreviation": "G", "is_enabled": True}]
    with (
        patch("web.routes.waiver.make_session", return_value=MagicMock()),
        patch("web.routes.waiver.get_league_key", return_value="419.l.1"),
        patch("web.routes.waiver.get_stat_categories", return_value=cats),
        patch("web.routes.waiver.cache.is_player_pool_stale", return_value=True),
        patch("web.routes.waiver.fetch_season_pool", return_value=pd.DataFrame()) as mock_fetch,
        patch("web.routes.waiver.cache.write_player_pool"),
        patch("web.routes.waiver.fetch_lastmonth_batch") as mock_lm,
    ):
        c.post("/api/waiver/players", data={"stats": ["Goals"], "period": "Season"},
               cookies={"session_id": "sid-test"})
    assert mock_fetch.call_count == 1
    mock_lm.assert_not_called()
