"""
Season leaderboard, all-play and the You card (analysis/season.py + /overview).

Pure-pandas tests on a tiny hand-built league, then the demo page. No network.
"""

from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

from analysis.season import (
    all_play,
    all_play_position,
    completed_weeks,
    percentiles,
    season_table,
)
from web.main import app

client = TestClient(app)


def _league() -> pd.DataFrame:
    # 3 teams, 3 weeks, 2 categories (Goals up, GAA down). Week 3 is "in progress".
    rows = [
        # week 1: A beats both, B beats C
        ("A", 1, 10, 2.0), ("B", 1, 8, 2.5), ("C", 1, 5, 3.0),
        # week 2: C beats both; A and B split (A goals, B GAA) -> tie
        ("A", 2, 9, 3.0), ("B", 2, 7, 2.0), ("C", 2, 12, 1.5),
        # week 3, partial: must not count
        ("A", 3, 0, float("nan")), ("B", 3, 1, float("nan")), ("C", 3, 0, float("nan")),
    ]
    return pd.DataFrame(
        [
            {"team_key": t, "team_name": t, "week": w, "games_played": 0,
             "Goals": g, "Goals Against Average": gaa}
            for t, w, g, gaa in rows
        ]
    )


def test_latest_week_is_left_out_as_in_progress():
    assert completed_weeks(_league()) == [1, 2]
    one = _league()[lambda d: d.week == 1]
    assert completed_weeks(one) == [1]


def test_all_play_counts_every_pairing_each_week():
    ap = all_play(_league()).set_index(["team_name", "week"])
    assert tuple(ap.loc[("A", 1)]) == (2, 0, 0)
    assert tuple(ap.loc[("C", 1)]) == (0, 2, 0)
    # week 2: A vs B splits 1-1 -> tie; both lose to C
    assert tuple(ap.loc[("A", 2)]) == (0, 1, 1)
    assert tuple(ap.loc[("B", 2)]) == (0, 1, 1)
    assert tuple(ap.loc[("C", 2)]) == (2, 0, 0)


def test_season_table_ranks_means_and_records_all_play():
    t = season_table(_league()).set_index("team_name")
    # means over weeks 1-2: Goals A 9.5, B 7.5, C 8.5; GAA A 2.5, B 2.25, C 2.25
    assert t.at["A", "Goals"] == 9.5
    # ranks: A (1, 3) avg 2; B (3, 1) avg 2; C (2, 1) avg 1.5
    assert t.at["C", "position"] == 1
    assert t.at["C", "avg_rank"] == 1.5
    assert (t.at["A", "ap_w"], t.at["A", "ap_l"], t.at["A", "ap_t"]) == (2, 1, 1)
    assert (t.at["C", "ap_w"], t.at["C", "ap_l"], t.at["C", "ap_t"]) == (2, 2, 0)


def test_move_compares_with_the_week_before():
    t = season_table(_league()).set_index("team_name")
    # after week 1 alone: A 1st, B 2nd, C 3rd. After week 2: C 1st (+2).
    assert t.at["C", "move"] == 2
    assert t.at["A", "move"] == -1


def test_percentile_counts_teams_beaten_ties_half():
    t = season_table(_league())
    p = percentiles(t, "A", ["Goals", "Goals Against Average"])
    assert p["Goals"] == 100.0  # best of 3 on goals
    assert p["Goals Against Average"] == 0.0  # worst GAA (lower is better)
    p_b = percentiles(t, "B", ["Goals Against Average"])
    assert p_b["Goals Against Average"] == 75.0  # beats A, ties C


def test_all_play_position_uses_win_percentage():
    t = season_table(_league())
    # A: (2 + .5) / 4 = .625; C: 2/4 = .5; B: (1 + .5)/4 = .375
    assert all_play_position(t, "A") == 1
    assert all_play_position(t, "B") == 3


def test_demo_overview_defaults_to_season_with_you_card():
    body = client.get("/demo/overview").text
    assert 'aria-label="Your season"' in body
    assert "You · AHO-V-O Crew" in body
    assert "Percentile in league" in body
    assert "All-play" in body
    assert 'class="card-bar-no">No. 5' in body
    assert 'aria-current="page">Season' in body
    # the week stepper belongs to the week view only
    assert 'aria-label="Previous week"' not in body
    # "You" is an icon, not a text pill
    assert 'aria-label="You"' in body
    assert "tag-you" not in body


def test_demo_overview_week_view_keeps_the_stepper_and_no_you_card():
    body = client.get("/demo/overview?view=week").text
    assert 'aria-label="Previous week"' in body
    assert 'aria-current="page">Week' in body
    assert 'aria-label="Your season"' not in body


# ---------------------------------------------------------------------------
# You card in Week view (Carlin, 2026-12-05): that week's percentiles and all-play
# ---------------------------------------------------------------------------

def test_week_view_shows_you_card_for_that_week():
    import re
    from fastapi.testclient import TestClient
    from web.main import app
    c = TestClient(app)
    page = c.get("/demo/overview?view=week").text
    assert 'aria-label="Your week"' in page
    m = re.search(r'aria-label="Against each other team this week: (\d+) won, (\d+) tied, (\d+) lost"', page)
    assert m and sum(int(x) for x in m.groups()) == 11  # 12-team demo league
    # the week fragment carries it too, so stepping weeks updates the card
    frag = c.get("/demo/overview/table", params={"week": 3}).text
    assert 'aria-label="Your week"' in frag and 'class="card-bar-no">No. ' in frag


def test_weak_categories_are_the_bottom_third_in_column_order():
    from analysis.season import weak_categories
    import pandas as pd
    rows = []
    for week in (1, 2, 3):
        for i, name in enumerate(["A", "B", "C"]):
            # A is best at Goals, worst at Hits; GAA: lower is better, A worst.
            rows.append({"team_key": f"t{i}", "team_name": name, "week": week,
                         "Goals": 10.0 - i, "Hits": 5.0 + i, "Goals Against Average": 3.0 - i})
    df = pd.DataFrame(rows)
    cols = ["Goals", "Hits", "Goals Against Average"]
    lower = frozenset({"Goals Against Average"})
    assert weak_categories(df, "A", cols, lower) == ["Hits", "Goals Against Average"]
    assert weak_categories(df, "C", cols, lower) == ["Goals"]
    assert weak_categories(df, None, cols, lower) == []
    assert weak_categories(df, "Nobody", cols, lower) == []
