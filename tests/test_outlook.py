"""Projected pace recipe and running hot / cold marks (analysis/outlook.py, spec 050)."""
import pytest

from analysis import outlook as o

CATS = [
    {"stat_name": "Goals", "abbreviation": "G", "is_enabled": True},
    {"stat_name": "Shots on Goal", "abbreviation": "SOG", "is_enabled": True},
    {"stat_name": "Faceoffs Won", "abbreviation": "FW", "is_enabled": True},
    {"stat_name": "Plus/Minus", "abbreviation": "+/-", "is_enabled": True},
    {"stat_name": "Hits", "abbreviation": "HIT", "is_enabled": True},
    {"stat_name": "Saves", "abbreviation": "SV", "is_enabled": True},
    {"stat_name": "Goals Against Average", "abbreviation": "GAA", "is_enabled": True},
    {"stat_name": "Blocks", "abbreviation": "BLK", "is_enabled": False},
]


def test_worked_example_goals():
    # Spec 050: 8 goals in 20 games, last season 20 in 82, typical forward 0.16 a game.
    prior = o.prior_rate(20, 82, 0.16)
    assert prior == pytest.approx((20 + 20 * 0.16) / 102)
    pace = o.projected_pace("G", 8, 20, 6, 12, prior)
    # w = 0 for goals: the last 30 days are ignored.
    assert pace == pytest.approx((0.40 * 20 + 60 * prior) / 80)
    assert pace == pytest.approx(0.27, abs=0.005)


def test_faceoffs_lean_on_recent_games():
    prior = 5.5
    pace = o.projected_pace("FW", 160, 20, 120, 12, prior)  # season 8.0, last 30 10.0
    base = 0.4 * 10.0 + 0.6 * 8.0
    assert pace == pytest.approx((base * 20 + 5 * prior) / 25)


def test_season_share_grows_with_games():
    prior = 0.2
    early = o.projected_pace("G", 4, 10, None, None, prior)   # 0.4 a game after 10
    late = o.projected_pace("G", 32, 80, None, None, prior)   # 0.4 a game after 80
    assert abs(late - 0.4) < abs(early - 0.4)


def test_unknown_skater_stat_uses_default_and_goalie_stats_are_skipped():
    assert o.recipe_for("SHP") == o.DEFAULT_WK
    assert o.recipe_for("GAA") is None
    assert o.projected_pace("SV", 300, 10, 100, 4, 25.0) is None


def test_rookie_prior_is_position_average():
    assert o.prior_rate(None, None, 0.3) == pytest.approx(0.3)


def test_no_season_games_returns_prior():
    assert o.projected_pace("G", 0, 0, None, None, 0.25) == pytest.approx(0.25)


def test_blend_player_and_projected_rates_skip_goalie_categories():
    player = {"player_key": "p1", "display_position": "C,LW"}
    season = {"games_played": 20, "Goals": 8, "Shots on Goal": 50, "Faceoffs Won": 160,
              "Plus/Minus": 4, "Hits": 20}
    l30 = {"games_played": 12, "Goals": 6, "Shots on Goal": 40, "Faceoffs Won": 120,
           "Plus/Minus": 3, "Hits": 15}
    pos = {"F": {"G": 0.16, "SOG": 2.0, "FW": 3.0, "+/-": 0.0, "HIT": 1.0},
           "D": {"G": 0.05, "SOG": 1.5, "FW": 0.0, "+/-": 0.0, "HIT": 1.5}}
    rates = o.projected_rates([player], {"p1": season}, {"p1": l30}, {}, pos, CATS)
    assert set(rates["p1"]) == {"Goals", "Shots on Goal", "Faceoffs Won", "Plus/Minus", "Hits"}
    assert rates["p1"]["Goals"] == pytest.approx((0.4 * 20 + 60 * 0.16) / 80)


def test_paced_lastmonth_keeps_games_played_and_goalie_stats():
    lm = {"p1": {"games_played": 10, "Goals": 5.0, "Saves": 0.0},
          "g1": {"games_played": 8, "Saves": 200.0, "Goals Against Average": 2.5}}
    out = o.paced_lastmonth(lm, {"p1": {"Goals": 0.3}})
    assert out["p1"]["games_played"] == 10
    assert out["p1"]["Goals"] == pytest.approx(3.0)  # 0.3 a game x 10 games
    assert out["g1"] == lm["g1"]


def test_position_averages_by_group_and_fallback():
    rows = [
        {"display_position": "C", "games_played": 10, "Goals": 3},
        {"display_position": "LW,RW", "games_played": 10, "Goals": 1},
        {"display_position": "G", "games_played": 10, "Goals": 0},
    ]
    avg = o.position_averages(rows, ["G"], {"G": "Goals"})
    assert avg["F"]["G"] == pytest.approx(0.2)
    assert avg["D"]["G"] == pytest.approx(0.2)  # no defencemen: falls back to forwards


@pytest.mark.parametrize(
    "abbr,projected,season,top,expected",
    [
        ("G", 0.27, 0.40, True, "hot"),       # 32 % under season pace
        ("G", 0.36, 0.40, True, None),        # only 10 % under
        ("G", 0.27, 0.40, False, None),       # not a top-half producer
        ("G", 0.50, 0.40, True, None),        # running cold is Shots / Hits only
        ("SOG", 3.2, 2.6, True, "cold"),
        ("HIT", 2.0, 1.6, True, "cold"),
        ("+/-", -1.0, 1.0, True, None),       # never marked
        ("G", 0.0, 0.0, True, None),          # no season pace
    ],
)
def test_category_marks(abbr, projected, season, top, expected):
    assert o.category_marks(abbr, projected, season, top) == expected


def test_player_mark_needs_two_hot_and_no_cold():
    assert o.player_mark({"Goals": "hot", "Points": "hot"}, ["Goals", "Points"]) == "hot"
    assert o.player_mark({"Goals": "hot"}, ["Goals", "Points"]) is None
    assert o.player_mark({"Goals": "hot", "Points": "hot", "Hits": "cold"},
                         ["Goals", "Points", "Hits"]) is None
    # Only categories in view count.
    assert o.player_mark({"Goals": "hot", "Points": "hot"}, ["Goals"]) is None


def test_mark_rows_uses_top_half_of_pool():
    rows = [
        {"key": "hot", "season_pace": {"Goals": 0.50}, "projected": {"Goals": 0.30}},
        {"key": "depth", "season_pace": {"Goals": 0.05}, "projected": {"Goals": 0.02}},
        {"key": "steady", "season_pace": {"Goals": 0.40}, "projected": {"Goals": 0.39}},
    ]
    marks = o.mark_rows(rows, CATS, ["Goals", "Saves"])
    assert set(marks) == {"hot"}  # the depth player's big % drop is not news
    assert marks["hot"]["cats"] == {"Goals": "hot"}
    assert marks["hot"]["hot"] == ["G"]
    assert marks["hot"]["player"] is None  # one category is not enough for the name line
