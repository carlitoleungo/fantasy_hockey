"""Projected pace and running hot/cold marks wired through data, cache and routes (spec 050).

The recipe maths is in tests/test_outlook.py; this covers the Yahoo fetches (patched
_get), the shared caches, web/outlook.py's fetch-only-missing logic, and the demo pages.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analysis import outlook
from data import cache, players
from web import outlook as outlook_data
from web.main import app

FIXTURES = Path(__file__).parent / "fixtures"
ID_TO_NAME = {"1": "Goals", "2": "Assists", "7": "Shots on Goal"}
SESSION = MagicMock()


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path))
    outlook_data._PREV_GAME_KEY.clear()


# --- data/players.py -------------------------------------------------------

def test_season_batch_uses_default_stats_type():
    with patch("data.players._get", return_value=load("players_page_lastmonth.json")) as get:
        df = players.fetch_season_batch(SESSION, ["nhl.p.1", "nhl.p.2"], ID_TO_NAME)
    url = get.call_args[0][1]
    assert url.endswith("/players;player_keys=nhl.p.1,nhl.p.2/stats")
    assert set(df["player_key"]) == {"nhl.p.1", "nhl.p.2"}
    assert df.set_index("player_key").loc["nhl.p.1", "games_played"] == 13


def test_prev_season_batch_asks_last_seasons_keys_and_maps_back():
    page = load("players_page_lastmonth.json")
    for p in page["fantasy_content"]["players"]["player"]:
        p["player_key"] = p["player_key"].replace("nhl.", "453.")
    with patch("data.players._get", return_value=page) as get:
        df = players.fetch_prev_season_batch(SESSION, ["465.p.1", "465.p.2"], ID_TO_NAME, "453")
    assert "player_keys=453.p.1,453.p.2/stats" in get.call_args[0][1]
    assert set(df["player_key"]) == {"465.p.1", "465.p.2"}


def _http_error(status: int):
    import requests

    resp = MagicMock()
    resp.status_code = status
    return requests.HTTPError(f"{status} error", response=resp)


def _page_for(url: str) -> dict:
    """A players page with one row per key in the URL (stats from the fixture's first row)."""
    keys = url.split("player_keys=")[1].split("/")[0].split(",")
    template = load("players_page_lastmonth.json")["fantasy_content"]["players"]["player"][0]
    rows = [{**template, "player_key": k} for k in keys]
    return {"fantasy_content": {"players": {"@count": str(len(rows)), "player": rows}}}


def test_prev_season_batch_drops_keys_yahoo_rejects():
    """One rookie (no last season) makes Yahoo 400 the whole call: split until he's isolated."""
    def get(_session, url):
        if "453.p.9" in url:
            raise _http_error(400)
        return _page_for(url)

    keys = [f"465.p.{i}" for i in range(1, 11)]
    with patch("data.players._get", side_effect=get) as mocked:
        df = players.fetch_prev_season_batch(SESSION, keys, ID_TO_NAME, "453")
    assert set(df["player_key"]) == set(keys) - {"465.p.9"}
    assert mocked.call_count <= 10  # a few halvings, not one call per player


def test_prev_season_batch_raises_when_every_key_is_rejected():
    """A 400 for every key is a bad request, not a batch of rookies: don't cache blanks."""
    with patch("data.players._get", side_effect=_http_error(400)):
        with pytest.raises(ValueError):
            players.fetch_prev_season_batch(SESSION, ["465.p.1", "465.p.2", "465.p.3"], ID_TO_NAME, "453")


def test_prev_season_batch_other_errors_propagate():
    with patch("data.players._get", side_effect=_http_error(401)):
        with pytest.raises(Exception):
            players.fetch_prev_season_batch(SESSION, ["465.p.1", "465.p.2"], ID_TO_NAME, "453")


def test_previous_game_key_reads_season_then_previous_game():
    responses = [
        {"fantasy_content": {"game": {"game_key": "465", "season": "2025"}}},
        {"fantasy_content": {"games": {"@count": "1", "game": {"game_key": "453", "season": "2024"}}}},
    ]
    with patch("data.players._get", side_effect=responses) as get:
        assert players.get_previous_game_key(SESSION, "465") == "453"
    assert "seasons=2024" in get.call_args_list[1][0][1]


def test_previous_game_key_none_when_no_game():
    responses = [
        {"fantasy_content": {"game": {"game_key": "465", "season": "2025"}}},
        {"fantasy_content": {"games": {"@count": "0"}}},
    ]
    with patch("data.players._get", side_effect=responses):
        assert players.get_previous_game_key(SESSION, "465") is None


def test_season_pool_parses_games_played():
    page = load("players_page_season.json")
    with patch("data.players._get", return_value=page):
        df = players.fetch_season_pool(SESSION, "nhl.l.1", "1", ID_TO_NAME)
    assert "games_played" in df.columns


# --- data/cache.py ---------------------------------------------------------

def test_prevseason_cache_never_goes_stale(monkeypatch):
    df = pd.DataFrame([{"player_key": "465.p.1", "games_played": 80, "Goals": 20.0}])
    cache.upsert_player_stats_cache("prevseason", "453_x", df)
    assert not cache.is_player_stats_stale("prevseason", "453_x")
    # Even far in the future: last season doesn't change.
    future = pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=200)
    monkeypatch.setattr(cache, "_now", lambda: future.to_pydatetime())
    assert not cache.is_player_stats_stale("prevseason", "453_x")
    assert cache.is_player_stats_stale("season", "x")  # absent


# --- web/outlook.py --------------------------------------------------------

def test_cached_fetches_only_missing_and_remembers_blanks():
    calls = []

    def fetch(keys):
        calls.append(list(keys))
        return pd.DataFrame([{"player_key": "a", "games_played": 70, "Goals": 10.0}])

    rows = outlook_data._cached("prevseason", "s", ["a", "rookie"], fetch)
    assert rows["a"]["Goals"] == 10.0
    assert rows["rookie"]["games_played"] == 0
    # Second request: everything is cached, including the rookie's blank row.
    outlook_data._cached("prevseason", "s", ["a", "rookie"], fetch)
    assert calls == [["a", "rookie"]]


def test_cached_survives_a_failed_fetch():
    import requests

    def fetch(keys):
        raise requests.RequestException("down")

    assert outlook_data._cached("season", "s", ["a"], fetch) == {}


def test_live_prev_stats_empty_without_previous_game():
    with patch("data.players.get_previous_game_key", return_value=None):
        assert outlook_data.live_prev_stats(SESSION, "465.l.1", ["465.p.1"], ID_TO_NAME) == {}


# --- analysis/outlook.py helpers -------------------------------------------

CATS = [
    {"stat_name": "Goals", "abbreviation": "G", "is_enabled": True},
    {"stat_name": "Shots on Goal", "abbreviation": "SOG", "is_enabled": True},
]
SKATER = {"player_key": "k", "display_position": "C"}


def test_paced_for_roster_without_season_keeps_last30():
    lm = {"k": {"games_played": 10, "Goals": 8.0}}
    assert outlook.paced_for_roster(lm, [SKATER], {}, {}, CATS) is lm


def test_paced_for_roster_rewrites_to_projected_pace():
    lm = {"k": {"games_played": 10, "Goals": 8.0, "Shots on Goal": 30.0}}
    season = {"k": {"games_played": 40, "Goals": 12.0, "Shots on Goal": 120.0}}
    paced = outlook.paced_for_roster(lm, [SKATER], season, {}, CATS)
    assert paced["k"]["games_played"] == 10
    # Hot last 30 (0.8 G/gm) is mostly ignored: goals lean on season and the prior.
    assert paced["k"]["Goals"] / 10 < 0.35


def test_player_marks_season_view_uses_season_and_last_season_only():
    players_ = [{"player_key": f"p{i}", "display_position": "C"} for i in range(4)]
    season = {f"p{i}": {"games_played": 30, "Goals": 3.0 + i, "Shots on Goal": 60.0} for i in range(4)}
    # p3 scored 6 in 30 (0.2/gm) but 0.05/gm last season: running hot.
    prev = {"p3": {"games_played": 80, "Goals": 4.0, "Shots on Goal": 160.0}}
    marks = outlook.player_marks(players_, season, {}, prev, CATS, ["Goals", "Shots on Goal"])
    assert marks["p3"]["cats"]["Goals"] == "hot"


def test_outlook_lines_flags_marked_categories():
    season = {"games_played": 30, "Goals": 12.0, "Shots on Goal": 60.0}
    prev = {"games_played": 80, "Goals": 8.0, "Shots on Goal": 170.0}
    lines = outlook.outlook_lines(SKATER, season, None, prev, CATS)
    assert [line["abbr"] for line in lines] == ["G"]
    assert lines[0]["mark"] == "hot" and lines[0]["projected"] < lines[0]["season"]


def test_outlook_lines_none_for_goalies():
    assert outlook.outlook_lines({"display_position": "G"}, {"games_played": 30}, None, None, CATS) == []


# --- demo pages ------------------------------------------------------------

@pytest.fixture
def client():
    return TestClient(app)


def test_demo_projection_shows_running_hot_marks(client):
    from data import demo
    r = client.get(f"/demo/projection/matchup?team_key={demo.get_my_team_key()}")
    assert r.status_code == 200
    assert 'class="trend trend-hot"' in r.text
    assert 'data-testid="trend-legend"' in r.text


def test_demo_projection_uses_projected_pace():
    from web.routes.projection import demo_matchup_inputs, projected_lastmonth
    inputs = demo_matchup_inputs()
    paced = projected_lastmonth(inputs)
    changed = [k for k in inputs["lastmonth_stats"] if paced[k] != inputs["lastmonth_stats"][k]]
    assert changed  # skaters move to projected pace
    goalie_keys = [p["player_key"] for p in inputs["my_roster"] + inputs["opp_roster"]
                   if "G" in p["display_position"].split(",")]
    assert all(paced[k] == inputs["lastmonth_stats"][k] for k in goalie_keys if k in paced)


def test_demo_waiver_rest_of_week_has_cell_marks(client):
    r = client.post("/demo/api/waiver/players", data={
        "stats": ["Goals", "Shots on Goal", "Hits"], "period": "Rest of week",
    })
    assert r.status_code == 200
    assert "tc-hot" in r.text or "tc-cold" in r.text
    assert "projected pace × games left" in r.text


def test_demo_preview_has_outlook_block(client):
    r = client.get("/demo/api/waiver/preview", params={
        "player_key": "465.p.30832", "name": "Logan Cooley", "team": "UTA", "pos": "C",
    })
    assert r.status_code == 200
    assert 'data-testid="preview-outlook"' in r.text
