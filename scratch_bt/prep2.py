"""NHL stats-API game logs -> one tidy player-game pickle per season (with names, shots against).

usage: python prep2.py NHL_DIR SEASON [SEASON ...]   e.g. 20252026
"""
import json, sys
import pandas as pd
D = sys.argv[1]
SK = {"goals": "G", "assists": "A", "points": "P", "plusMinus": "PM", "penaltyMinutes": "PIM",
      "ppPoints": "PPP", "shots": "SOG", "totalFaceoffWins": "FW", "hits": "HIT", "blockedShots": "BLK"}
for season in sys.argv[2:]:
    k = ["playerId", "gameId"]
    s = pd.DataFrame(json.load(open(f"{D}/{season}_skater_summary.json")))
    r = pd.DataFrame(json.load(open(f"{D}/{season}_skater_realtime.json")))
    f = pd.DataFrame(json.load(open(f"{D}/{season}_skater_faceoffwins.json")))
    df = s[k + ["gameDate", "teamAbbrev", "positionCode", "skaterFullName", "goals", "assists", "points", "plusMinus",
                "ppPoints", "shots", "penaltyMinutes"]].rename(columns={"skaterFullName": "name"})
    df = df.merge(r[k + ["hits", "blockedShots"]], on=k, how="left").merge(f[k + ["totalFaceoffWins"]], on=k, how="left")
    df = df.rename(columns=SK)
    df["grp"] = df.positionCode.map(lambda p: "D" if p == "D" else "F")
    g = pd.DataFrame(json.load(open(f"{D}/{season}_goalie_summary.json")))
    g = g[k + ["gameDate", "teamAbbrev", "goalieFullName", "gamesStarted", "wins", "goalsAgainst", "saves", "shotsAgainst",
               "shutouts", "timeOnIce"]]
    g = g.rename(columns={"goalieFullName": "name", "wins": "W", "goalsAgainst": "GA", "saves": "SV", "shotsAgainst": "SA",
                          "shutouts": "SO", "timeOnIce": "TOI", "gamesStarted": "GS"})
    g["TOI"] = g.TOI / 60.0
    g["grp"] = "G"; g["positionCode"] = "G"
    out = pd.concat([df, g], ignore_index=True)
    num = ["G", "A", "P", "PM", "PIM", "PPP", "SOG", "FW", "HIT", "BLK", "W", "GA", "SV", "SA", "SO", "TOI", "GS"]
    out[num] = out[num].fillna(0).astype(float)
    out["date"] = pd.to_datetime(out.gameDate)
    out = out.drop(columns=["gameDate"])
    out.to_pickle(f"{D}/{season}_v2.pkl")
    print(season, out.shape, out.grp.value_counts().to_dict())
