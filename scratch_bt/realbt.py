"""Backtest win-chance methods on REAL Yahoo league weeks.

Yahoo gives: weeks, final scoreboards (truth), daily rosters with lineup slots and status.
NHL stats-API game logs give each player's per-game lines (for banked stats and rates).

usage: python realbt.py YAHOO_OUT_DIR NHL_DIR RESULT_DIR
  YAHOO_OUT_DIR: settings.json, weeks.csv, scoreboard.csv, rosters.csv (from the Yahoo pull)
  NHL_DIR: <season>_v2.pkl from prep2.py for each league season AND the season before it
"""
import sys, os, re, json, math, unicodedata
import numpy as np, pandas as pd
from scipy.stats import norm
from scipy.optimize import minimize_scalar

YD, ND, RD = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(RD, exist_ok=True)
S = 500
RAW = ["G", "A", "P", "PM", "PIM", "PPP", "SOG", "FW", "HIT", "BLK", "W", "GA", "SV", "SA", "SO", "TOI"]
I = {c: i for i, c in enumerate(RAW)}
SKC = ["G", "A", "P", "PM", "PIM", "PPP", "SOG", "FW", "HIT", "BLK"]
# internal code -> column-name candidates (lower-cased, spaces removed) in Yahoo files
CANDS = {"G": ["g", "goals"], "A": ["a", "assists"], "P": ["p", "points"], "PM": ["+/-", "plus/minus", "plusminus", "pm"],
         "PIM": ["pim", "penaltyminutes"], "PPP": ["ppp", "powerplaypoints"], "SOG": ["sog", "shotsongoal"],
         "FW": ["fw", "faceoffswon", "fow"], "HIT": ["hit", "hits"], "BLK": ["blk", "blocks", "blockedshots"],
         "W": ["w", "wins"], "GAA": ["gaa", "goalsagainstaverage"], "SVP": ["sv%", "savepercentage", "svpct", "sv_pct"],
         "SV": ["sv", "saves"], "SO": ["sho", "shutouts", "so"], "GA": ["ga", "goalsagainst"]}
LOWER = {"GAA", "GA"}
RATE = {"GAA", "SVP"}
OUT_STATUSES = {"IR", "IR-LT", "IR-NR", "O", "NA", "SUSP"}
INACTIVE_SLOTS = {"BN", "IR", "IR+", "IL", "IL+", "NA"}
YAHOO_TO_NHL = {"LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "MON": "MTL", "WAS": "WSH", "CLS": "CBJ",
                "CAL": "CGY", "NAS": "NSH", "VEG": "VGK", "UTAH": "UTA", "ARI": "UTA"}
V2 = {"G": (0, 60), "A": (.1, 40), "P": (.15, 30), "PPP": (.25, 40), "SOG": (.2, 15), "FW": (.4, 5),
      "HIT": (.25, 10), "BLK": (.15, 30), "PIM": (.05, 80), "PM": (.1, 60)}
log = open(f"{RD}/report.txt", "w")
def say(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); log.write(s + "\n"); log.flush()

def norm_col(c):
    return re.sub(r"\s+", "", str(c).lower())

def resolve(cols, code, prefix=""):
    m = {norm_col(c): c for c in cols}
    for cand in CANDS[code]:
        if prefix + cand in m:
            return m[prefix + cand]
    return None

def nname(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s.replace("-", " "))
    return re.sub(r"\s+", " ", s).strip()

def season_key(v):
    y = int(re.search(r"\d{4}", str(v)).group())
    return f"{y}{y + 1}"

# ---------------- Yahoo data ----------------
weeks = pd.read_csv(f"{YD}/weeks.csv")
sb = pd.read_csv(f"{YD}/scoreboard.csv")
ro = pd.read_csv(f"{YD}/rosters.csv", dtype=str)
say("weeks cols:", list(weeks.columns)); say("scoreboard cols:", list(sb.columns)); say("rosters cols:", list(ro.columns))
wcol = lambda *names: next(c for c in weeks.columns if norm_col(c) in names)
W_START, W_END = wcol("start", "start_date", "week_start"), wcol("end", "end_date", "week_end")
weeks["start"] = pd.to_datetime(weeks[W_START]); weeks["end"] = pd.to_datetime(weeks[W_END])
ro["date"] = pd.to_datetime(ro["date"])
for _d in (weeks, sb, ro):
    _d["season"] = _d["season"].astype(str)
ro["status"] = ro["status"].fillna("")
ro["selected_position"] = ro["selected_position"].fillna("BN")

# league categories = those with a value column in the scoreboard
CATS = [c for c in ["G", "A", "P", "PM", "PIM", "PPP", "SOG", "FW", "HIT", "BLK", "W", "GA", "GAA", "SV", "SVP", "SO"]
        if resolve(sb.columns, c) is not None and resolve(sb.columns, c, "win_") is not None]
say("league categories:", CATS)
NCAT = len(CATS)

def yahoo_val(row, code):
    v = row[resolve(sb.columns, code)]
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan

# ---------------- NHL data ----------------
seasons = sorted(set(season_key(s) for s in weeks.season))
NHL = {}
for s in seasons + [f"{int(s[:4]) - 1}{s[:4]}" for s in seasons]:
    p = f"{ND}/{s}_v2.pkl"
    if os.path.exists(p) and s not in NHL:
        NHL[s] = pd.read_pickle(p).sort_values(["date", "gameId"]).reset_index(drop=True)
say("NHL seasons loaded:", sorted(NHL))

class Season:
    def __init__(self, key):
        self.df = df = NHL[key]
        self.prior = NHL.get(f"{int(key[:4]) - 1}{key[:4]}")
        self.grp = df.groupby("playerId").grp.first()
        tg = df[["teamAbbrev", "date"]].drop_duplicates()
        self.tg = {t: np.sort(g.date.values) for t, g in tg.groupby("teamAbbrev")}
        self.P = {pid: (g.date.values, g[RAW].values, g.teamAbbrev.values) for pid, g in df.groupby("playerId")}
        self.names = df.groupby("playerId").agg(name=("name", "last"), team=("teamAbbrev", "last"), grp=("grp", "first"))
        self.names["n"] = self.names.name.map(nname)
        pr = self.prior
        if pr is not None:
            sk = pr[pr.grp != "G"]; g = sk.groupby("playerId")
            self.prior_gp = g.size(); self.prior_rate = g[SKC].sum().div(self.prior_gp, axis=0)
            ref = self.prior_rate[self.prior_gp >= 20]; self.MU = ref.mean()
        else:
            self.prior_gp = pd.Series(dtype=float); self.prior_rate = pd.DataFrame(columns=SKC)
            self.MU = df[df.grp != "G"][SKC].mean()

    def window(self, pid, a, b):
        d, X, _ = self.P[pid]
        return X[np.searchsorted(d, np.datetime64(a)):np.searchsorted(d, np.datetime64(b))]

    def line_on(self, pid, day):
        X = self.window(pid, day, day + pd.Timedelta(days=1))
        return X.sum(0) if len(X) else None

    def team_of(self, pid, t):
        d, _, tm = self.P[pid]
        i = np.searchsorted(d, np.datetime64(t)) - 1
        return tm[max(i, 0)]

    def team_n(self, team, a, b):
        d = self.tg.get(team)
        if d is None:
            return 0
        return int(np.searchsorted(d, np.datetime64(b)) - np.searchsorted(d, np.datetime64(a)))

SEAS = {s: Season(s) for s in seasons}

# ---------------- map Yahoo players to NHL ids ----------------
pl = ro.drop_duplicates(["season", "player_key"])[["season", "player_key", "name", "nhl_team", "positions"]]
idmap, unmatched = {}, []
for _, r in pl.iterrows():
    se = SEAS[season_key(r.season)]
    cand = se.names[se.names.n == nname(r["name"])]
    isg = "G" in str(r.positions).replace("GP", "").split(",") or str(r.positions).strip() == "G"
    if len(cand) > 1:
        c2 = cand[(cand.grp == "G") == isg]
        cand = c2 if len(c2) else cand
    if len(cand) > 1:
        c2 = cand[cand.team == YAHOO_TO_NHL.get(r.nhl_team, r.nhl_team)]
        cand = c2 if len(c2) else cand
    if len(cand) >= 1:
        idmap[(r.season, r.player_key)] = cand.index[0]
    else:
        unmatched.append((r.season, r["name"], r.nhl_team))
say(f"player matching: {len(idmap)} matched, {len(unmatched)} unmatched (players who never played an NHL game "
    f"that season are expected here): {unmatched[:25]}")
ro["pid"] = [idmap.get((s, k)) for s, k in zip(ro.season, ro.player_key)]

# ---------------- helpers ----------------
def to_cats(raw):
    raw = np.atleast_2d(raw)
    out = np.empty((raw.shape[0], NCAT))
    for i, c in enumerate(CATS):
        if c == "GAA":
            t = raw[:, I["TOI"]]; out[:, i] = np.where(t > 0, 60 * raw[:, I["GA"]] / np.maximum(t, 1e-9), np.nan)
        elif c == "SVP":
            sa = raw[:, I["SA"]]; out[:, i] = np.where(sa > 0, raw[:, I["SV"]] / np.maximum(sa, 1e-9), np.nan)
        else:
            out[:, i] = raw[:, I[c]]
    return out

def cat_result(a, b):
    a = np.asarray(a, float); b = np.asarray(b, float)
    lo = np.array([c in LOWER for c in CATS])
    win = np.where(lo, a < b, a > b); lose = np.where(lo, a > b, a < b)
    r = np.where(win, 1.0, np.where(lose, 0.0, 0.5))
    na, nb = np.isnan(a), np.isnan(b)
    r = np.where(na & ~nb, 0.0, np.where(nb & ~na, 1.0, np.where(na & nb, 0.5, r)))
    return r

def week_from_cats(r):
    w, l = (r == 1).sum(-1), (r == 0).sum(-1)
    return np.where(w > l, 1.0, np.where(w < l, 0.0, 0.5))

def week_normal(ps, need):
    ps = np.asarray(ps); var = (ps * (1 - ps)).sum()
    return float(norm.cdf((ps.sum() - need) / math.sqrt(var))) if var > 0 else float(ps.sum() > need)

def v2_rate(se, pid, t, l30):
    sea = se.window(pid, pd.Timestamp("2000-01-01"), t)
    if not len(sea):
        return None
    gp = len(sea); r_sea = sea.mean(0); r30 = l30.mean(0) if len(l30) else r_sea
    out = r_sea.copy()
    has_prior = pid in se.prior_gp.index and se.prior_gp[pid] >= 10
    for c in SKC:
        w, k = V2[c]; i = I[c]
        blend = w * r30[i] + (1 - w) * r_sea[i]
        if has_prior:
            pc = (se.prior_rate.loc[pid, c] * se.prior_gp[pid] + se.MU[c] * 20) / (se.prior_gp[pid] + 20)
            out[i] = (blend * gp + k * pc) / (gp + k)
        else:
            out[i] = blend
    return out

def goalie_params(se, pid, t, team):
    a = t - pd.Timedelta(days=30)
    X = se.window(pid, a, t)
    if not len(X):
        return None
    Y = se.window(pid, pd.Timestamp("2000-01-01"), t)
    starts = max(Y[:, I["TOI"]].sum() / 60, 1)
    share = min(1.0, X[:, I["TOI"]].sum() / 60 / max(se.team_n(team, a, t), 1))
    return (share, Y[:, I["W"]].sum() / starts, Y[:, I["GA"]].sum() / starts,
            Y[:, I["SA"]].sum() / starts, Y[:, I["SV"]].sum() / max(Y[:, I["SA"]].sum(), 1))

def param_sims(sk_list, g_list, banked, rng):
    tot = np.tile(banked, (S, 1))
    for r, n in sk_list:
        lam = lambda c: np.full((S, n), max(r[I[c]], 0.0))
        G = rng.poisson(lam("G")); A = rng.poisson(lam("A")); Pt = G + A
        pshare = min(1.0, r[I["PPP"]] / r[I["P"]]) if r[I["P"]] > 0 else 0.0
        add = np.zeros((S, len(RAW)))
        vals = {"G": G, "A": A, "P": Pt, "PPP": rng.binomial(Pt, pshare),
                "SOG": G + rng.poisson(np.maximum(lam("SOG") - lam("G"), 0)),
                "PIM": rng.poisson(rng.gamma(1 / 3.0, 3.0 * np.maximum(lam("PIM"), 1e-9))),
                "PM": np.round(rng.normal(r[I["PM"]] + 0.6 * (Pt - lam("G") - lam("A")), 1.1)),
                "FW": rng.poisson(lam("FW")), "HIT": rng.poisson(lam("HIT")), "BLK": rng.poisson(lam("BLK"))}
        for c, v in vals.items():
            add[:, I[c]] = v.sum(1)
        tot += add
    for (share, w, ga, sa, svp), n in g_list:
        st = rng.random((S, n)) < share
        GA = rng.poisson(ga, (S, n))
        W = rng.random((S, n)) < np.clip(w + 0.17 * (ga - GA), 0.02, 0.98)
        SA = np.maximum(rng.poisson(sa, (S, n)), GA)
        SV = SA - GA
        tot[:, I["W"]] += (st & W).sum(1); tot[:, I["GA"]] += (st * GA).sum(1)
        tot[:, I["SA"]] += (st * SA).sum(1); tot[:, I["SV"]] += (st * SV).sum(1)
        tot[:, I["SO"]] += (st & W & (GA == 0)).sum(1); tot[:, I["TOI"]] += 60 * st.sum(1)
    return to_cats(tot)

# ---------------- reconstruct banked stats and check them ----------------
def active_rows(day_rows):
    return day_rows[~day_rows.selected_position.isin(INACTIVE_SLOTS)]

ro_by = {k: g for k, g in ro.groupby(["season", "date", "team_key"])}

def banked(season, team, a, b):
    se = SEAS[season_key(season)]
    tot = np.zeros(len(RAW))
    for day in pd.date_range(a, b - pd.Timedelta(days=1)):
        rows = ro_by.get((season, day, team))
        if rows is None:
            continue
        for pid in active_rows(rows).pid.dropna():
            x = se.line_on(pid, day)
            if x is not None:
                tot += x
    return tot

# sanity: rebuilt full-week totals vs Yahoo scoreboard
chk = []
for _, r in sb.iterrows():
    wk = weeks[(weeks.season == r.season) & (weeks.week == r.week)].iloc[0]
    reb = to_cats(banked(r.season, r.team_key, wk.start, wk.end + pd.Timedelta(days=1)))[0]
    chk.append([yahoo_val(r, c) for c in CATS] + list(reb))
chk = np.array(chk)
say("\nRebuilt weekly totals (NHL logs x Yahoo daily lineups) vs Yahoo scoreboard:")
for i, c in enumerate(CATS):
    y, x = chk[:, i], chk[:, NCAT + i]; ok = ~np.isnan(y) & ~np.isnan(x)
    say(f"  {c:4s} exact {np.mean(np.isclose(y[ok], x[ok], atol={'GAA': 0.006, 'SVP': 0.0006}.get(c, 0.5))):.0%}  "
        f"mean abs diff {np.mean(np.abs(y[ok] - x[ok])):.3f}  (yahoo mean {np.mean(y[ok]):.2f})")

# ---------------- backtest ----------------
recs_c, recs_w = [], []
rng = np.random.default_rng(7)
for (season, wk_no), wk in weeks.set_index(["season", "week"]).iterrows():
    games = sb[(sb.season == season) & (sb.week == wk_no)]
    if games.empty:
        continue
    se = SEAS[season_key(season)]
    prior_weeks = sb[(sb.season == season) & (sb.week < wk_no)]
    swing = None
    if prior_weeks.week.nunique() >= 2:
        H = pd.DataFrame({c: [yahoo_val(r, c) for _, r in prior_weeks.iterrows()] for c in CATS})
        H["team"] = prior_weeks.team_key.values
        dev = H[CATS] - H.groupby("team")[CATS].transform("mean")
        dof = (H.groupby("team")[CATS].count() - 1).clip(lower=0).sum()
        swing = np.sqrt((dev ** 2).sum() / dof).values
    start, end = wk.start, wk.end
    length = (end - start).days + 1
    pairs = set()
    for _, r in games.iterrows():
        pairs.add(tuple(sorted((r.team_key, r.opponent_key))))
    for off in sorted({o for o in (length - 7, length - 5, length - 3, length - 1) if o >= 0}):
        t = start + pd.Timedelta(days=off)
        dl = (end - t).days + 1
        proj = {}
        for team in set(games.team_key):
            rows = ro_by.get((season, t, team))
            if rows is None:
                continue
            bk = banked(season, team, start, t)
            m = {k: bk.copy() for k in ("app", "fix_all", "fix_active", "v2_active")}
            rate_num = {c: 0.0 for c in RATE}; rate_w = {c: 0.0 for c in RATE}
            sk_act, g_act, sk_all, g_all = [], [], [], []
            for _, p in rows.iterrows():
                if p.selected_position in ("IR", "IR+", "IL", "IL+", "NA") or p.status in OUT_STATUSES or pd.isna(p.pid):
                    continue
                pid = p.pid
                active = p.selected_position not in INACTIVE_SLOTS
                team_nhl = se.team_of(pid, t)
                n = se.team_n(team_nhl, t, end + pd.Timedelta(days=1))
                if n == 0:
                    continue
                l30 = se.window(pid, t - pd.Timedelta(days=30), t)
                isg = se.grp[pid] == "G"
                if isg:
                    if not len(l30):
                        continue
                    per_app = l30.mean(0)
                    per_team = l30.sum(0) / max(se.team_n(team_nhl, t - pd.Timedelta(days=30), t), len(l30))
                    m["app"] += per_app * n
                    for c in RATE:
                        if c in CATS:
                            v = to_cats(per_app)[0][CATS.index(c)]
                            if not np.isnan(v):
                                rate_num[c] += v * n; rate_w[c] += n
                    m["fix_all"] += per_team * n
                    if active:
                        m["fix_active"] += per_team * n; m["v2_active"] += per_team * n
                    gp = goalie_params(se, pid, t, team_nhl)
                    if gp:
                        g_all.append((gp, n))
                        if active:
                            g_act.append((gp, n))
                else:
                    if len(l30):
                        m["app"] += l30.mean(0) * n; m["fix_all"] += l30.mean(0) * n
                        if active:
                            m["fix_active"] += l30.mean(0) * n
                    r2 = v2_rate(se, pid, t, l30)
                    if r2 is not None:
                        sk_all.append((r2, n))
                        if active:
                            m["v2_active"] += r2 * n; sk_act.append((r2, n))
            cats = {k: to_cats(v)[0] for k, v in m.items()}
            for c in RATE:   # the app replaces rate stats with the goalies' games-weighted last-30 average
                if c in CATS and rate_w[c]:
                    cats["app"][CATS.index(c)] = rate_num[c] / rate_w[c]
            proj[team] = dict(cats=cats, sim_act=param_sims(sk_act, g_act, bk, rng), sim_all=param_sims(sk_all, g_all, bk, rng))
        for a, b in pairs:
            if a not in proj or b not in proj:
                continue
            ra = games[games.team_key == a].iloc[0]
            res = np.array([{"W": 1.0, "L": 0.0, "T": 0.5}.get(str(ra[resolve(sb.columns, c, "win_")]).strip().upper()[:1], np.nan)
                            for c in CATS])
            wk_out = float(week_from_cats(res))
            base = dict(season=season, week=wk_no, dl=dl, a=a, b=b)
            ps = {}
            if swing is not None:
                for name, key, need in (("current_app", "app", NCAT // 2 + 0.5), ("fix_bugs_bench_counted", "fix_all", NCAT / 2),
                                        ("fix_bugs_active_only", "fix_active", NCAT / 2), ("v2_projection_swing", "v2_active", NCAT / 2)):
                    mg = proj[a]["cats"][key] - proj[b]["cats"][key]
                    mg = np.where([c in LOWER for c in CATS], -mg, mg)
                    sd = math.sqrt(2) * swing * math.sqrt(min(dl, 7) / 7)
                    pc = np.where(np.isnan(mg), 0.5, norm.cdf(np.nan_to_num(mg / np.maximum(sd, 1e-9))))
                    ps[name] = (pc, week_normal(pc, need))
            for name, key in (("player_sim", "sim_act"), ("player_sim_bench_counted", "sim_all")):
                r = cat_result(proj[a][key], proj[b][key])
                ps[name] = (r.mean(0), float(week_from_cats(r).mean()))
            for name, (pc, pw) in ps.items():
                for i, c in enumerate(CATS):
                    if not np.isnan(res[i]):
                        recs_c.append((*base.values(), name, c, float(pc[i]), float(res[i])))
                recs_w.append((*base.values(), name, pw, wk_out))
    say(f"done {season} week {wk_no}: {len(recs_w)} week predictions so far")

cols = ["season", "week", "dl", "a", "b", "method"]
C = pd.DataFrame(recs_c, columns=cols + ["cat", "p", "y"]); W = pd.DataFrame(recs_w, columns=cols + ["p", "y"])
C.to_csv(f"{RD}/category_predictions.csv", index=False); W.to_csv(f"{RD}/week_predictions.csv", index=False)

# ---------------- scoring ----------------
def ll(p, y):
    p = np.clip(p, 1e-3, 1 - 1e-3); return -(y * np.log(p) + (1 - y) * np.log(1 - p))
# compare on the same rows: weeks where every method made a prediction
keys = ["season", "week", "dl", "a", "b"]
full = W.groupby(keys).method.nunique(); full = full[full == W.method.nunique()].index
W = W.set_index(keys).loc[full].reset_index(); C = C.set_index(keys).loc[full].reset_index()
say(f"\nScored rows: {len(W) // W.method.nunique()} matchup checkpoints, {len(C) // C.method.nunique()} category outcomes per method "
    f"(weeks with at least 2 earlier weeks). Brier: coin flip = 0.250, lower is better.")
dlb = lambda d: np.select([d >= 6, d >= 4, d >= 2], ["Mon (6-7+ days)", "Wed (4-5)", "Fri (2-3)"], "Sun (1)")
for X, nm in ((C, "CATEGORY"), (W, "WEEK")):
    X = X.assign(br=(X.p - X.y) ** 2, ll=ll(X.p, X.y), when=dlb(X.dl))
    say(f"\n== {nm} Brier by checkpoint ==")
    t = X.pivot_table(index="method", columns="when", values="br")
    say(t.assign(all=X.groupby("method").br.mean()).round(4).to_string())
    say(f"-- {nm} log loss --"); say(X.pivot_table(index="method", columns="when", values="ll").round(4).to_string())
    # bootstrap CI of each method's Brier minus current_app, resampling (season, week)
    gb = X.groupby(["season", "week", "method"]).br.agg(["sum", "count"]).reset_index()
    wkeys = gb[["season", "week"]].drop_duplicates().values
    bs = {m: [] for m in X.method.unique()}
    for _ in range(1000):
        pick = wkeys[rng.integers(0, len(wkeys), len(wkeys))]
        sel = pd.DataFrame(pick, columns=["season", "week"]).merge(gb, on=["season", "week"])
        tot = sel.groupby("method")[["sum", "count"]].sum(); br = tot["sum"] / tot["count"]
        for m in bs:
            bs[m].append(br[m] - br["current_app"])
    say(f"-- {nm}: Brier change vs current_app, 95% interval (resampling weeks; negative = better) --")
    for m in sorted(bs):
        v = np.array(bs[m]); say(f"  {m:28s} {np.mean(v):+.4f}  [{np.percentile(v, 2.5):+.4f}, {np.percentile(v, 97.5):+.4f}]")
bins = [0, .15, .3, .5, .65, .85, 1.0001]; lab = ["<15", "15-30", "30-50", "50-65", "65-85", "85+"]
for X, nm in ((C, "category"), (W, "week")):
    for m in ("current_app", "player_sim"):
        x = X[X.method == m].assign(b=lambda d: pd.cut(d.p, bins, labels=lab, right=False), when=lambda d: dlb(d.dl))
        t = x.groupby(["when", "b"], observed=True).agg(n=("y", "size"), said=("p", "mean"), happened=("y", "mean")).round(2)
        say(f"\n-- {nm} calibration, {m} --"); say(t.to_string())
    say(f"\n-- {nm}: mean predicted vs mean outcome --"); say(X.groupby("method")[["p", "y"]].mean().round(3).to_string())
say("\n-- per-category Brier, all checkpoints --")
say(C.assign(br=(C.p - C.y) ** 2).pivot_table(index="cat", columns="method", values="br").round(3).to_string())
