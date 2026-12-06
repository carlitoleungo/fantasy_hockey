"""Page speed (2026-12-06): the vectorised all-play must match the pairwise definition."""

import numpy as np
import pandas as pd

from analysis.season import all_play
from analysis.team_scores import LOWER_IS_BETTER, category_winner, stat_columns
from data import demo


def _reference(df, weeks, lower):
    """The old cell-by-cell definition, kept as the oracle."""
    cols = stat_columns(df)
    rows = []
    for week in weeks:
        wk = df[df["week"] == week].set_index("team_name")
        for a in wk.index:
            w = l = t = 0
            for b in wk.index:
                if a == b:
                    continue
                res = [category_winner(wk.at[a, c], wk.at[b, c], c in lower) for c in cols]
                diff = res.count("a") - res.count("b")
                w, l, t = w + (diff > 0), l + (diff < 0), t + (diff == 0)
            rows.append({"team_name": a, "week": int(week), "w": w, "l": l, "t": t})
    return pd.DataFrame(rows, columns=["team_name", "week", "w", "l", "t"])


def test_all_play_matches_pairwise_definition_on_demo_season():
    df = demo.get_matchups()
    weeks = sorted(int(w) for w in df["week"].unique())
    got = all_play(df, weeks, LOWER_IS_BETTER)
    pd.testing.assert_frame_equal(got, _reference(df, weeks, LOWER_IS_BETTER), check_dtype=False)


def test_all_play_nan_and_lower_is_better_tie_like_category_winner():
    df = pd.DataFrame({
        "team_key": ["k1", "k2", "k3"],
        "team_name": ["A", "B", "C"],
        "week": [1, 1, 1],
        "games_played": [3, 3, 3],
        "Goals": [5.0, 3.0, np.nan],
        "Goals Against Average": [2.0, 3.0, 2.0],
    })
    got = all_play(df, [1], LOWER_IS_BETTER)
    pd.testing.assert_frame_equal(got, _reference(df, [1], LOWER_IS_BETTER), check_dtype=False)
    a = got[got["team_name"] == "A"].iloc[0]
    assert (a["w"], a["l"], a["t"]) == (1, 0, 1)  # beats B; ties C (NaN goals, equal GAA)
