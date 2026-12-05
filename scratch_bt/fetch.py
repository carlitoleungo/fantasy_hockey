import json, sys, time, urllib.parse, urllib.request, os
season = sys.argv[1]; out = sys.argv[2]
y1 = int(season[:4]); y2 = y1 + 1
months = [(y1, m) for m in (10, 11, 12)] + [(y2, m) for m in (1, 2, 3, 4)]
sort = json.dumps([{"property": "gameId", "direction": "ASC"}, {"property": "playerId", "direction": "ASC"}])
import subprocess
def get(url):
    for i in range(5):
        try:
            out = subprocess.run(["curl", "-sS", "-f", "-m", "60", url], capture_output=True, check=True).stdout
            return json.loads(out)
        except Exception as e:
            time.sleep(2 * (i + 1)); err = e
    raise err
def pull(kind, report):
    rows = []
    for (y, m) in months:
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        exp = f'seasonId={season} and gameTypeId=2 and gameDate>="{y}-{m:02d}-01" and gameDate<"{ny}-{nm:02d}-01"'
        start = 0
        while True:
            q = urllib.parse.urlencode({"isAggregate": "false", "isGame": "true", "start": start, "limit": 100, "sort": sort, "cayenneExp": exp})
            d = get(f"https://api.nhle.com/stats/rest/en/{kind}/{report}?{q}")
            rows += d["data"]; total = d["total"]
            assert total < 10000, (y, m, total)
            start += 100
            if start >= total: break
            time.sleep(0.05)
        print(season, kind, report, y, m, total, flush=True)
    json.dump(rows, open(os.path.join(out, f"{season}_{kind}_{report}.json"), "w"))
REPORTS = [tuple(x.split("/")) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else [("skater", "summary"), ("skater", "realtime"), ("skater", "faceoffwins"), ("goalie", "summary")]
for kind, report in REPORTS:
    pull(kind, report)
