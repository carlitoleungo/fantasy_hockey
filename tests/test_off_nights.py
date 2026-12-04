"""The off-night rule: fewer than half the league's teams play that night."""

from datetime import date

from analysis.off_nights import off_night_games, off_nights

MON, SUN = date(2026, 1, 5), date(2026, 1, 11)


def _teams(n: int) -> list[str]:
    return [f"T{i:02d}" for i in range(n)]


def _slate(**nights: int) -> dict[str, list[str]]:
    """nights: day-of-month -> number of teams playing (league of 32 via a busy filler)."""
    return {f"2026-01-{int(d[1:]):02d}": _teams(n) for d, n in nights.items()}


def test_quiet_night_is_off_and_busy_night_is_not():
    slate = {**_slate(d5=6, d6=24), "2026-01-07": _teams(32)}
    assert off_nights(slate, MON, SUN)[:2] == ["2026-01-05", "2026-01-08"]
    assert "2026-01-06" not in off_nights(slate, MON, SUN)


def test_exactly_half_is_not_an_off_night():
    """32 teams: 8 games (16 teams) is normal, 7 games (14 teams) is an off-night."""
    slate = {"2026-01-05": _teams(16), "2026-01-06": _teams(14), "2026-01-07": _teams(32)}
    result = off_nights(slate, MON, date(2026, 1, 7))
    assert result == ["2026-01-06"]


def test_night_with_no_games_is_off_and_dates_outside_week_never_returned():
    slate = {"2026-01-04": _teams(2), "2026-01-06": _teams(32), "2026-01-12": _teams(2)}
    result = off_nights(slate, MON, SUN)
    assert "2026-01-05" in result  # no entry at all
    assert "2026-01-04" not in result and "2026-01-12" not in result


def test_empty_slate_makes_every_night_off():
    assert len(off_nights({}, MON, SUN)) == 7


def test_total_teams_override():
    slate = {"2026-01-05": _teams(10), "2026-01-06": _teams(12)}
    assert off_nights(slate, MON, date(2026, 1, 6)) == []  # 12 teams in slate: 10*2 < 12 is false
    assert off_nights(slate, MON, date(2026, 1, 6), total_teams=32) == ["2026-01-05", "2026-01-06"]


def test_off_night_games_counts_only_off_nights_the_team_plays():
    slate = {"2026-01-05": ["EDM", "TOR"], "2026-01-06": ["EDM", "BOS"], "2026-01-07": ["BOS"]}
    nights = ["2026-01-05", "2026-01-07"]
    assert off_night_games("EDM", slate, nights) == 1
    assert off_night_games("BOS", slate, nights) == 1
    assert off_night_games("NYR", slate, nights) == 0
