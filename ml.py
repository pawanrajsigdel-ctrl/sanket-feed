"""Learning from the saved history, once a day, with no server and no database. Three jobs:
1. GROUPS (unsupervised): companies are grouped by how they behave (return, swing, size, trading, valuation, dividends, broker concentration) with k-means,
   and each company gets its 3 nearest look-alikes. Used for "stocks like X".
2. UNUSUAL TODAY: volume and price move today against the stock's own last 60 days (robust z-scores).
3. BROKER SIGNAL TEST (supervised): do the brokers' biggest net buys of the last 5 and 20 days, together with price and volume, say anything about the next 20 days?
   A gradient-boosted model is trained on the early years, tuned on the middle years and tested ONLY on the latest period it never saw.
   The result is stored with its honest out-of-sample numbers. The site shows a stock's score only if the test beat chance; otherwise it says there is no reliable signal.
data/derived/ml.json. Reads files in this repository only. Run after stocktable.py: python ml.py"""
import bisect, glob, gzip, json, math, os
import datetime as dt
import numpy as np

D = "data"


def load(p, default=None):
    try:
        return json.load(gzip.open(p)) if p.endswith(".gz") else json.load(open(p))
    except Exception:
        return default if default is not None else {}


T = load(f"{D}/derived/stocktable.json")
ROWS, LAST = T.get("rows", {}), T.get("d", "")
ADJ = (load(f"{D}/adj/all.json.gz").get("rows") or {})
out = {"d": LAST, "rows": {}}

# ---------------------------------------------------------------- 1. groups
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score

comp = {s: v for s, v in ROWS.items() if v["ty"] == "Company share" and v.get("days", 0) >= 250 and v.get("r1y") is not None}
FEATS = [("r1y", lambda v: v["r1y"]), ("vola", lambda v: v.get("vola")), ("mdd", lambda v: v.get("mdd")),
         ("tov", lambda v: math.log10(max(v.get("tov20", 0), 1))), ("size", lambda v: math.log10(max(v.get("mcap", 0), 1)) if v.get("mcap") else None),
         ("pbv", lambda v: min(max(v["pbv"], 0), 10) if v.get("pbv") is not None else None), ("roe", lambda v: min(max(v["roe"], -30), 40) if v.get("roe") is not None else None),
         ("dy", lambda v: v.get("dy") if v.get("dy") is not None else 0.0), ("conc", lambda v: v.get("conc")), ("offhi", lambda v: v.get("offhi"))]
syms = sorted(comp)
X = np.array([[f(comp[s]) if f(comp[s]) is not None else np.nan for _, f in FEATS] for s in syms], dtype=float)
med = np.nanmedian(X, axis=0)
X = np.where(np.isnan(X), med, X)
mu, sdv = X.mean(0), X.std(0) + 1e-9
Z = (X - mu) / sdv
best = None
for k in range(4, 9):
    km = KMeans(n_clusters=k, n_init=10, random_state=7).fit(Z)
    sil = silhouette_score(Z, km.labels_)
    if best is None or sil > best[0] + 0.01:
        best = (sil, k, km)
sil, K, km = best
names = [n for n, _ in FEATS]


def describe(c):
    """Plain words for what stands out about a group, from its centre against all companies."""
    z = km.cluster_centers_[c]
    words = []
    pick = sorted(range(len(names)), key=lambda i: -abs(z[i]))[:3]
    txt = {"r1y": ("rose strongly in the past year", "fell in the past year"), "vola": ("swing a lot day to day", "move calmly"),
           "mdd": ("had only shallow dips this year", "had deep falls this year"), "tov": ("trade heavily", "trade thinly"),
           "size": ("are large", "are small"), "pbv": ("trade at a high price to book value", "trade near or below book value"),
           "roe": ("earn a high return on equity", "earn little on equity"), "dy": ("pay a good cash dividend", "pay little or no cash dividend"),
           "conc": ("have a few brokers holding a large part of the public shares", "have broker holdings spread thin"),
           "offhi": ("are near their 52-week high", "are far below their 52-week high")}
    for i in pick:
        if abs(z[i]) < 0.5:
            continue
        words.append(txt[names[i]][0 if z[i] > 0 else 1])
    return "Companies that " + (", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else (words[0] if words else "sit near the middle on most measures"))


groups = {}
for c in range(K):
    mem = [syms[i] for i in range(len(syms)) if km.labels_[i] == c]
    groups[str(c)] = {"n": len(mem), "say": describe(c), "med": {k: round(float(np.median([comp[m][k] for m in mem if comp[m].get(k) is not None])), 2) for k in ("r1y", "vola", "pbv", "roe", "dy") if any(comp[m].get(k) is not None for m in mem)}}
for i, s in enumerate(syms):
    d = np.sqrt(((Z - Z[i]) ** 2).sum(1))
    nb = [syms[j] for j in np.argsort(d)[1:4]]
    out["rows"][s] = {"g": int(km.labels_[i]), "like": nb}
out["groups"] = groups
print("groups: k=%d silhouette=%.2f over %d companies" % (K, sil, len(syms)))

# ---------------------------------------------------------------- 2. unusual today
for s, v in ROWS.items():
    if v["ty"] != "Company share":
        continue
    j = load(f"{D}/prices/{s}.json.gz")
    r = [x for x in (j.get("rows") or []) if x[4]]
    if len(r) < 70:
        continue
    q = np.array([x[6] or 0 for x in r[-61:-1]], dtype=float)
    ch = np.array([abs(x[5] or 0) for x in r[-61:-1]], dtype=float)
    mq, sq = np.median(q), np.median(np.abs(q - np.median(q))) * 1.4826 + 1e-9
    mc, sc = np.median(ch), np.median(np.abs(ch - np.median(ch))) * 1.4826 + 1e-9
    vz, cz = (r[-1][6] - mq) / sq if r[-1][6] is not None else 0, (abs(r[-1][5] or 0) - mc) / sc
    out["rows"].setdefault(s, {})["z"] = [round(float(min(vz, 99)), 1), round(float(min(cz, 99)), 1)]

# ---------------------------------------------------------------- 3. broker signal test
H, STEP = 20, 4  # look 20 trading days ahead; one sample every 4 days so the samples overlap less
RISE = 10.0
feat_names = ["nb5", "ns5", "nb20", "ns20", "top1", "mom20", "mom60", "vr", "offhi", "vol"]
samples, latest = [], {}
for f in sorted(glob.glob(f"{D}/prices/*.json.gz")):
    s = os.path.basename(f)[:-8]
    if ROWS.get(s, {}).get("ty") != "Company share":
        continue
    pr = [x for x in (load(f).get("rows") or []) if x[4] and x[4] > 0]
    if len(pr) < 300:
        continue
    ev = ADJ.get(s) or []
    fct, k, ac = 1.0, 0, []
    for e in ev:
        fct *= e[1]
    for x in pr:
        while k < len(ev) and ev[k][0] <= x[0]:
            fct /= ev[k][1]
            k += 1
        ac.append(x[4] * fct)
    dates = [x[0] for x in pr]
    idx = {d: i for i, d in enumerate(dates)}
    days = {}
    for p in sorted(glob.glob(f"{D}/story/y/*/{s}.json.gz")) + [f"{D}/story/{s}.json.gz"]:
        for d in (load(p).get("days") or []):
            days[d["d"]] = d
    if len(days) < 200:
        continue
    # per trading day: top net buyers' shares and top net sellers' shares, as a part of that day's volume
    nbq = np.zeros(len(pr))
    nsq = np.zeros(len(pr))
    top1 = np.zeros(len(pr))
    have = np.zeros(len(pr), dtype=bool)
    for d, x in days.items():
        i = idx.get(d)
        if i is None or not x.get("qty"):
            continue
        a = sum(b[1] for b in (x.get("nb") or [])[:5]) / x["qty"]
        b_ = sum(b[1] for b in (x.get("ns") or [])[:5]) / x["qty"]
        nbq[i], nsq[i], have[i] = a, b_, True
        top1[i] = ((x.get("nb") or [[0, 0]])[0][1]) / x["qty"]
    qty = np.array([x[6] or 0 for x in pr], dtype=float)
    ac = np.array(ac)
    cs = lambda a: np.concatenate([[0], np.cumsum(a)])
    cnb, cns, cq = cs(nbq), cs(nsq), cs(qty)
    n = len(pr)
    for i in range(260, n, 1):
        if not have[i - 19:i + 1].all():
            continue
        fut = None
        if i + H < n:
            fut = (ac[i + H] / ac[i] - 1) * 100
        elif i != n - 1:
            continue
        w5, w20 = slice(i - 4, i + 1), slice(i - 19, i + 1)
        vr = (qty[i - 19:i + 1].mean() + 1) / (qty[i - 259:i - 19].mean() + 1)
        row = [nbq[w5].mean(), nsq[w5].mean(), nbq[w20].mean(), nsq[w20].mean(), top1[w5].mean(),
               (ac[i] / ac[i - 20] - 1) * 100, (ac[i] / ac[i - 60] - 1) * 100, vr, (ac[i] / ac[i - 250:i + 1].max() - 1) * 100,
               math.log10(qty[i - 19:i + 1].mean() + 1)]
        if i == n - 1:
            latest[s] = row
        if fut is not None and (i % STEP == 0):
            samples.append((dates[i], row, 1 if fut >= RISE else 0, fut, s))

samples.sort(key=lambda t: t[0])
if len(samples) > 5000:
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.metrics import roc_auc_score
    ds = [t[0] for t in samples]
    X_ = np.array([t[1] for t in samples])
    y_ = np.array([t[2] for t in samples])
    f_ = np.array([t[3] for t in samples])
    cut1, cut2 = bisect.bisect_left(ds, "2024-01-01"), bisect.bisect_left(ds, "2025-07-01")
    tr, va, te = slice(0, cut1), slice(cut1, cut2), slice(cut2, len(ds))
    m = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=150, l2_regularization=5.0, random_state=7).fit(X_[tr], y_[tr])
    res = {}
    for nm, sl in (("train", tr), ("tune", va), ("test", te)):
        p = m.predict_proba(X_[sl])[:, 1]
        auc = roc_auc_score(y_[sl], p) if len(set(y_[sl])) > 1 else None
        top = p >= np.quantile(p, 0.9)
        res[nm] = {"n": int(len(p)), "base": round(float(y_[sl].mean()) * 100, 1), "auc": round(float(auc), 3) if auc else None,
                   "top_hit": round(float(y_[sl][top].mean()) * 100, 1), "top_avg": round(float(f_[sl][top].mean()), 1), "all_avg": round(float(f_[sl].mean()), 1)}
    ok = res["test"]["auc"] is not None and res["test"]["auc"] >= 0.56 and res["tune"]["auc"] is not None and res["tune"]["auc"] >= 0.56 and res["test"]["top_hit"] >= res["test"]["base"] * 1.25
    # which inputs the model leans on, measured on the test period (how much the score falls when one input is scrambled)
    rng = np.random.default_rng(7)
    base_auc = res["test"]["auc"] or 0.5
    imp = {}
    for j, nm in enumerate(feat_names):
        Xs = X_[te].copy()
        rng.shuffle(Xs[:, j])
        imp[nm] = round(float(base_auc - roc_auc_score(y_[te], m.predict_proba(Xs)[:, 1])), 3)
    out["model"] = {"what": f"chance that a stock rises {RISE:.0f}% or more over the next {H} trading days, from broker net buying, price and volume", "trained": f"{ds[0]} to 2023-12-31", "tuned": "2024-01-01 to 2025-06-30",
                    "tested": "2025-07-01 onward (never seen in training)", "res": res, "useful": bool(ok), "inputs": imp, "samples": len(samples)}
    if ok:
        for s, row in latest.items():
            out["rows"].setdefault(s, {})["sc"] = round(float(m.predict_proba(np.array([row]))[0, 1]) * 100, 1)
    print("broker signal test:", json.dumps(res), "useful=%s" % ok)
else:
    out["model"] = {"useful": False, "samples": len(samples), "what": "not enough broker history to test"}
    print("broker signal: only", len(samples), "samples")

os.makedirs(f"{D}/derived", exist_ok=True)
json.dump(out, open(f"{D}/derived/ml.json", "w"), separators=(",", ":"))
print("ml.json written,", len(out["rows"]), "stocks")
for c, g in groups.items():
    print(c, g["n"], g["say"], g["med"])
