"""What has usually happened next, in past NEPSE data. A base-rate study from the saved files, written to data/derived/basestudy.json.

Two parts:
  1. Situations in a stock's own price and volume (RSI under 30, a close at the 52-week high, a volume spike on a rising day,
     a fall of 40% or more from the 52-week high, a close far below the 200-day average): the next 20 and 60 trading days, against all days.
  2. Company notices (the promoter lock-in ending): the 5, 20 and 60 trading days after the notice, against the NEPSE index over the same days.

Prices are adjusted for bonus and right shares with the same factors the app uses. Numbers describe the past; they are not a forecast.
No database is used: it only reads files already in this repository."""
import gzip, json, glob, os, re, time
import numpy as np

D = "data/"
H = (20, 60)


def gz(p):
    return json.load(gzip.open(D + p, "rt"))


def adjusted(rows, facts):
    """rows: [d, o, h, l, c, chg, qty, amt]. Returns dates, adjusted close, volume."""
    d = [r[0] for r in rows]
    c = np.array([float(r[4]) for r in rows])
    v = np.array([float(r[6] or 0) for r in rows])
    f = np.ones(len(d))
    for ev in facts:
        ed, fac = ev[0], float(ev[1])
        if 0 < fac <= 1.5:
            for i, x in enumerate(d):
                if x < ed:
                    f[i] *= fac
    return d, c * f, v


def rsi(c, n=14):
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    dl = np.diff(c)
    g, l = np.where(dl > 0, dl, 0.0), np.where(dl < 0, -dl, 0.0)
    ag, al = g[:n].mean(), l[:n].mean()
    for i in range(n, len(dl)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + l[i]) / n
        out[i + 1] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def roll_mean(x, n):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        cs = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def roll_max(x, n):
    out = np.full(len(x), np.nan)
    for i in range(n - 1, len(x)):
        out[i] = x[i - n + 1:i + 1].max()
    return out


def summarize(vals):
    a = np.array(vals, dtype=float)
    a = a[np.isfinite(a)]
    if len(a) < 30:
        return None
    return {"n": int(len(a)), "median": round(float(np.median(a)), 2), "p25": round(float(np.percentile(a, 25)), 2), "p75": round(float(np.percentile(a, 75)), 2), "up": round(float((a > 0).mean() * 100), 1)}


def main():
    adj = gz("adj/all.json.gz")["rows"]
    table = json.load(open(D + "derived/stocktable.json"))["rows"]
    syms = [s for s, r in table.items() if r.get("ty") == "Company share"]
    cond_names = {
        "rsi_low": "RSI under 30 (oversold)",
        "at_high": "close at a new 52-week high",
        "vol_spike_up": "volume at least 3 times the 20-day average on a rising day",
        "deep_dd": "40% or more below the 52-week high",
        "far_below_200": "more than 20% below the 200-day average",
    }
    fwd = {k: {h: [] for h in H} for k in list(cond_names) + ["all"]}
    series = {}
    for s in syms:
        p = D + "prices/%s.json.gz" % s
        if not os.path.exists(p):
            continue
        rows = gz("prices/%s.json.gz" % s)["rows"]
        if len(rows) < 320:
            continue
        d, c, v = adjusted(rows, adj.get(s, []))
        series[s] = (d, c)
        r = rsi(c)
        hi252 = roll_max(c, 252)
        ma200 = roll_mean(c, 200)
        v20 = roll_mean(v, 20)
        prev = np.roll(c, 1)
        for i in range(260, len(c) - max(H)):
            if not (c[i] > 0):
                continue
            conds = ["all"]
            if r[i] < 30:
                conds.append("rsi_low")
            if c[i] >= hi252[i] - 1e-9:
                conds.append("at_high")
            if v20[i] > 0 and v[i] >= 3 * v20[i] and c[i] > prev[i]:
                conds.append("vol_spike_up")
            if c[i] <= 0.6 * hi252[i]:
                conds.append("deep_dd")
            if c[i] < 0.8 * ma200[i]:
                conds.append("far_below_200")
            for h in H:
                ret = (c[i + h] / c[i] - 1) * 100
                if abs(ret) > 400:   # a data break, not a return
                    continue
                for k in conds:
                    fwd[k][h].append(ret)
    out = {"updated": time.strftime("%Y-%m-%d"), "stocks": len(series), "situations": {}, "lockin": None}
    for k, name in [("all", "any day")] + list(cond_names.items()):
        out["situations"][k] = {"name": name, **{"d%d" % h: summarize(fwd[k][h]) for h in H}}

    # promoter lock-in ending: the notice day to 5, 20 and 60 trading days later, against the NEPSE index
    idx = gz("index/NEPSE.json.gz")["rows"]
    idates = [r[0] for r in idx]
    ic = np.array([float(r[4]) for r in idx])
    ipos = {x: i for i, x in enumerate(idates)}
    ev = []
    for p in glob.glob(D + "events/*.json.gz"):
        for r in gz("events/" + os.path.basename(p))["rows"]:
            t = r["t"]
            if re.search(r"(end|expir|over|releas|complet)\w*[^|]{0,30}lock ?-?in|lock ?-?in[^|]{0,30}(end|expir|over|releas|complet)", t, re.I):
                m = re.search(r"\[([A-Z0-9]+)\]\s*$", t)
                if m:
                    ev.append((m.group(1), r["d"], t))
    seen, cases = set(), []
    for s, dd, t in sorted(ev, key=lambda x: x[1]):
        if (s, dd[:7]) in seen or s not in series:
            continue
        seen.add((s, dd[:7]))
        d, c = series[s]
        j = next((i for i, x in enumerate(d) if x >= dd), None)
        if j is None:
            continue
        row = {"s": s, "d": dd}
        for h in (5, 20, 60):
            if j + h < len(c) and d[j] in ipos:
                ji = ipos[d[j]]
                if ji + h < len(ic):
                    row["r%d" % h] = (c[j + h] / c[j] - 1) * 100
                    row["x%d" % h] = row["r%d" % h] - (ic[ji + h] / ic[ji] - 1) * 100
        cases.append(row)
    # other company notices: the same measure (change after the notice day, and against the index)
    KINDS = {
        "book_close": ("a book closure notice (dividend or AGM)", lambda t: re.search(r"book ?clos", t, re.I) and not re.search(r"right", t, re.I)),
        "right_close": ("a right-share book closure notice", lambda t: re.search(r"book ?clos", t, re.I) and re.search(r"right", t, re.I)),
        "dividend": ("a dividend or bonus declaration", lambda t: re.search(r"(dividend|bonus)", t, re.I) and re.search(r"(declar|propos|approv|announc)", t, re.I) and not re.search(r"(listing|book ?clos|minute)", t, re.I)),
    }
    allrows = []
    for p in glob.glob(D + "events/*.json.gz"):
        allrows += gz("events/" + os.path.basename(p))["rows"]
    out["events"] = {}
    for key, (label, test) in KINDS.items():
        seen2, cs = set(), []
        for r in sorted(allrows, key=lambda r: r["d"]):
            t = r["t"]
            if not test(t):
                continue
            toks = re.findall(r"[\[\(\-]\s*([A-Z][A-Z0-9]{1,7})\s*[\]\)]?\s*\.?\s*$|\(([A-Z][A-Z0-9]{1,7})\)|\[([A-Z][A-Z0-9]{1,7})\]", t)
            syms = {x for tk in toks for x in tk if x in series}
            if len(syms) != 1:
                continue
            sy = syms.pop()
            if (sy, r["d"][:7]) in seen2:
                continue
            seen2.add((sy, r["d"][:7]))
            d, c = series[sy]
            j = next((i for i, x in enumerate(d) if x >= r["d"]), None)
            if j is None or d[j] not in ipos:
                continue
            ji = ipos[d[j]]
            row = {"d": r["d"]}
            for h in (5, 20, 60):
                if j + h < len(c) and ji + h < len(ic):
                    row["r%d" % h] = (c[j + h] / c[j] - 1) * 100
                    row["x%d" % h] = row["r%d" % h] - (ic[ji + h] / ic[ji] - 1) * 100
            cs.append(row)
        ev_out = {"name": label, "notices": len(cs), "since": cs[0]["d"] if cs else None}
        for h in (5, 20, 60):
            a = np.array([x["r%d" % h] for x in cs if "r%d" % h in x])
            b = np.array([x["x%d" % h] for x in cs if "x%d" % h in x])
            if len(a) >= 30:
                ev_out["d%d" % h] = {"n": int(len(a)), "median": round(float(np.median(a)), 2), "p25": round(float(np.percentile(a, 25)), 2), "p75": round(float(np.percentile(a, 75)), 2), "down": round(float((a < 0).mean() * 100), 1), "vs_index": round(float(np.median(b)), 2)}
        out["events"][key] = ev_out
        print("event", key, json.dumps(ev_out))
    lk = {"notices": len(cases)}
    for h in (5, 20, 60):
        a = np.array([x["r%d" % h] for x in cases if "r%d" % h in x])
        b = np.array([x["x%d" % h] for x in cases if "x%d" % h in x])
        if len(a) >= 8:
            lk["d%d" % h] = {"n": int(len(a)), "median": round(float(np.median(a)), 2), "p25": round(float(np.percentile(a, 25)), 2), "p75": round(float(np.percentile(a, 75)), 2), "down": round(float((a < 0).mean() * 100), 1), "vs_index": round(float(np.median(b)), 2)}
    lk["since"] = cases[0]["d"] if cases else None
    out["lockin"] = lk if cases else None
    json.dump(out, open(D + "derived/basestudy.json", "w"), separators=(",", ":"))
    print("stocks", len(series))
    for k, v in out["situations"].items():
        print("%-14s %-62s d20 %s | d60 %s" % (k, v["name"], v["d20"], v["d60"]))
    print("lockin", json.dumps(out["lockin"]))


if __name__ == "__main__":
    main()
