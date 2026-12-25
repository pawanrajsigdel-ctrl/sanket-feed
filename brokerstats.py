"""Broker figures for the Brokers page, computed ONLY from the verified archive in this repository (no network, no database).
Inputs : data/broker/<no>.json.gz (every day's Rs bought/sold per broker, from the floorsheet; its daily total matches the price files' turnover to 0.1%),
         data/pos/<year>/<SYMBOL>.json.gz (shares bought/sold per broker per stock per day), data/prices, data/adj/all.json.gz
Outputs: data/derived/brokers.json        windows (1,5,10,30,90,250 trading days): Rs bought, sold, share of market, same-day churn, stocks; and the 10-day record after heavy buying
         data/derived/brokertop.json.gz   per broker and window: the stocks it was net buying and net selling most (shares, about Rs)
         data/derived/brokerdays.json.gz  net Rs per broker per day for the last 250 days, and the top-5 share of market turnover per day
Run after the close:  python brokerstats.py"""
import bisect, glob, gzip, io, json, os, datetime as dt
from collections import defaultdict

WINS = [1, 5, 10, 30, 90, 250]
EDGE_YEARS = 3          # the hit-rate record looks at the last three years
MIN_SHARE = 0.10        # a "heavy buying" case: the broker net bought at least 10% of that stock's volume that day, and it was one of its three biggest net buys
MIN_CASES = 20


def jz(p):
    with gzip.open(p, "rt") as f:
        return json.load(f)


def write_gz(path, obj):
    raw = json.dumps(obj, separators=(",", ":")).encode()
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as g:
        g.write(raw)
    open(path, "wb").write(buf.getvalue())


def main():
    bro = {}
    for f in glob.glob("data/broker/*.json.gz"):
        d = jz(f)
        bro[int(d["b"])] = {r[0]: r for r in d["rows"]}
    days = sorted({d for rows in bro.values() for d in rows})
    last = days[-1]
    mk = {d: sum(rows[d][2] for rows in bro.values() if d in rows) for d in days}
    print("brokers", len(bro), "days", len(days), "last", last)

    # ---- windows from the broker files (exact rupees)
    win = {}
    for n in WINS:
        w = days[-n:]
        wset = set(w)
        tb = sum(mk[d] for d in w)
        rows = {}
        for no, rr in bro.items():
            b = sum(rr[d][2] for d in w if d in rr)
            s = sum(rr[d][4] for d in w if d in rr)
            if b + s <= 0:
                continue
            rows[no] = [round(b), round(s), round((b + s) / (2 * tb) * 100, 3) if tb else 0]
        win[n] = {"from": w[0], "to": w[-1], "days": len(w), "total": round(tb), "rows": rows}

    # ---- stock level (pos files): churn and top stocks
    start = days[-max(WINS)]
    yrs = sorted({start[:4], last[:4]})
    price = {}
    for f in glob.glob("data/prices/*.json.gz"):
        d = jz(f)
        price[d["s"]] = {r[0]: r for r in d["rows"]}
    wstart = {n: days[-n] for n in WINS}
    churn_num = {n: defaultdict(float) for n in WINS}
    churn_den = {n: defaultdict(float) for n in WINS}
    stk = {n: defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0])) for n in WINS}   # window -> broker -> stock -> [net shares, net Rs about, days]
    nstock = {n: defaultdict(set) for n in WINS}
    for y in yrs:
        for f in glob.glob("data/pos/%s/*.json.gz" % y):
            d = jz(f)
            s = d["s"]
            pr = price.get(s, {})
            for day, b, bq, sq in d["rows"]:
                if day < start:
                    continue
                p = pr.get(day)
                vw = (p[7] / p[6]) if p and p[6] else 0
                for n in WINS:
                    if day < wstart[n]:
                        continue
                    churn_num[n][b] += 2 * min(bq, sq)
                    churn_den[n][b] += bq + sq
                    nstock[n][b].add(s)
                    x = stk[n][b][s]
                    x[0] += bq - sq
                    x[1] += (bq - sq) * vw
                    x[2] += 1
    for n in WINS:
        for no, r in win[n]["rows"].items():
            den = churn_den[n].get(no, 0)
            r.append(round(churn_num[n].get(no, 0) / den * 100, 1) if den else None)
            r.append(len(nstock[n].get(no, ())))
    top = {}
    for n in (5, 10, 30, 90, 250):
        t = {}
        for no, m in stk[n].items():
            items = [(s, v[0], v[1], v[2]) for s, v in m.items()]
            buy = sorted([i for i in items if i[1] > 0], key=lambda i: -i[2])[:8]
            sell = sorted([i for i in items if i[1] < 0], key=lambda i: i[2])[:8]
            t[no] = {"b": [[s, round(q), round(a), k] for s, q, a, k in buy], "s": [[s, round(q), round(a), k] for s, q, a, k in sell]}
        top[n] = t

    # ---- per day: net Rs per broker, top-5 share of turnover
    nd = days[-max(WINS):]
    net = {no: [round((rr[d][2] - rr[d][4]) / 1e5) if d in rr else 0 for d in nd] for no, rr in bro.items()}
    top5 = []
    for d in nd:
        t = sorted(((rr[d][2] + rr[d][4]) / 2 for rr in bro.values() if d in rr), reverse=True)
        top5.append(round(sum(t[:5]) / mk[d] * 100, 1) if mk[d] else None)

    # ---- the record after heavy buying: stock higher 10 trading days later? (prices adjusted for bonus and rights)
    adj = jz("data/adj/all.json.gz")["rows"]
    ser = {}
    for s, pr in price.items():
        ds = sorted(pr)
        ev = sorted((e[0], e[1]) for e in adj.get(s, []) if e[1])
        exd = [e[0] for e in ev]
        # factor product of every ex-date AFTER a day: suffix products
        suf = [1.0] * (len(ev) + 1)
        for i in range(len(ev) - 1, -1, -1):
            suf[i] = suf[i + 1] * ev[i][1]
        a = []
        for d in ds:
            i = bisect.bisect_right(exd, d)      # events with ex-date > d start at i
            a.append(pr[d][4] / suf[i] if suf[i] else pr[d][4])
        ser[s] = (ds, a, {d: i for i, d in enumerate(ds)})
    ey = dt.date.fromisoformat(last).replace(year=dt.date.fromisoformat(last).year - EDGE_YEARS).isoformat()
    base_n = base_up = 0
    base_r = []
    for s, (ds, a, ix) in ser.items():
        for i, d in enumerate(ds):
            if d < ey or i + 10 >= len(ds) or not pr_ok(price[s][d]):
                continue
            if (dt.date.fromisoformat(ds[i + 10]) - dt.date.fromisoformat(d)).days > 25:
                continue
            r = a[i + 10] / a[i] - 1
            base_n += 1
            base_up += r > 0
            base_r.append(r)
    base = [round(base_up / base_n * 100, 1), round(med(base_r) * 100, 2)] if base_n else [None, None]
    edge = {}
    for no, rr in bro.items():
        n = up = 0
        rets = []
        for d, r in rr.items():
            if d < ey:
                continue
            for s, q in r[5]:
                if s not in ser:
                    continue
                ds, a, ix = ser[s]
                i = ix.get(d)
                if i is None or i + 10 >= len(ds):
                    continue
                vol = price[s][d][6]
                if not vol or q < MIN_SHARE * vol:
                    continue
                if (dt.date.fromisoformat(ds[i + 10]) - dt.date.fromisoformat(d)).days > 25:
                    continue
                ret = a[i + 10] / a[i] - 1
                n += 1
                up += ret > 0
                rets.append(ret)
        if n >= MIN_CASES:
            edge[no] = [n, round(up / n * 100, 1), round(med(rets) * 100, 2)]

    # the same figures in the shape the site's older pages already read (data/snap/brokers_days_<N>.json), so every page shows the same, verified numbers
    os.makedirs("data/snap", exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for n in WINS:
        w = win[n]
        br = []
        for no, r in sorted(w["rows"].items(), key=lambda kv: -(kv[1][0] + kv[1][1])):
            e = edge.get(no)
            br.append({"broker": no, "name": None, "buy": r[0], "sell": r[1], "net": r[0] - r[1], "share": r[2], "both": r[3], "stocks": r[4], "edge": {"n": e[0], "hit10": e[1], "avg10": e[2]} if e else None})
        json.dump({"success": True, "days": w["days"], "from": w["from"], "to": w["to"], "brokers": br, "_snap": stamp, "source": "verified floorsheet archive"}, open("data/snap/brokers_days_%d.json" % n, "w"), separators=(",", ":"))
    os.makedirs("data/derived", exist_ok=True)
    out = {"asof": last, "days": len(days), "edge": edge, "base": base, "edge_from": ey, "edge_rule": "net bought >= %d%% of the stock's volume that day, among the broker's three biggest net buys; %d+ cases" % (MIN_SHARE * 100, MIN_CASES), "win": {str(n): win[n] for n in WINS}}
    json.dump(out, open("data/derived/brokers.json", "w"), separators=(",", ":"))
    write_gz("data/derived/brokertop.json.gz", {"asof": last, "top": {str(n): {str(k): v for k, v in t.items()} for n, t in top.items()}})
    write_gz("data/derived/brokerdays.json.gz", {"asof": last, "days": nd, "net": {str(k): v for k, v in net.items()}, "top5": top5})
    print("edge brokers", len(edge), "base", base, "size", os.path.getsize("data/derived/brokers.json"))


def med(x):
    x = sorted(x)
    k = len(x)
    return x[k // 2] if k % 2 else (x[k // 2 - 1] + x[k // 2]) / 2


def pr_ok(r):
    return r[6] and r[4]


if __name__ == "__main__":
    main()
