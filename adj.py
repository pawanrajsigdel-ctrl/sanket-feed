"""Price adjustments for bonus and right shares, for every company, from the dividend/right records and the traded prices.
Writes data/adj/all.json.gz: {meta, rows:{SYM:[[ex-date, factor, kind, label, how, book-close], ...]}} oldest first.
  factor  = price after / price before the adjustment (<1). To compare old prices with today's, divide every close BEFORE the ex-date by the factor.
  how     = 'drop'  the ex-date was found as the day the traded price fell by about the expected amount
            'news'  matches NEPSE's own 'Price Adjusted' notice (exact price)
            'rule'  no clear drop, so the day NEPSE normally adjusts (see OFFSET) is used
  Rights: ex price = (close + ratio x issue price) / (1 + ratio)  (the standard theoretical price)
  Bonus : ex price = close / (1 + bonus%)."""
import gzip, json, os, re, sys, time, datetime as D
OUT = "data/adj"
OFFSET = 0  # measured: most ex-dates fall on the first trading day on or after the book-close date


def jz(p):
    with gzip.open(p, "rt") as f: return json.load(f)


def ratio(s):
    m = re.match(r"\s*([\d.]+)\s*:\s*([\d.]+)", s or "")
    if not m: return None
    a, b = float(m.group(1)), float(m.group(2))
    return b / a if a > 0 else None


def news():
    out = {}
    try:
        for n in json.load(open("data/off/news.json")):
            m = re.search(r"\(([A-Z0-9]+)\)\s*is Rs\.?\s*([\d.,]+)\s*for\s*([\d.]+)%\s*(Bonus|Right)\D*.*previous closing price of Rs\.?\s*([\d.,]+)", n.get("b", ""), re.S)
            if m:
                out.setdefault(m.group(1), []).append({"d": n["d"], "adj": float(m.group(2).replace(",", "").rstrip(".")), "pct": float(m.group(3)), "k": m.group(4).lower(), "prev": float(m.group(5).replace(",", "").rstrip("."))})
    except Exception as e:
        print("news skipped", e)
    return out


def events(sym, dv, rt):
    ev = []
    for r in dv.get(sym, []):
        if r[1] and r[1] > 0 and r[5]:
            ev.append({"k": "bonus", "bc": r[5], "x": r[1] / 100.0, "fy": r[0], "lab": "%g%% bonus" % r[1]})
    for r in rt.get(sym, []):
        q = ratio(r[2]); bc = r[7]
        try: K = float(r[4])
        except Exception: K = 100.0
        if q and bc:
            ev.append({"k": "right", "bc": bc, "x": q, "K": K, "fy": "", "lab": "%g%% right @ Rs %g" % (round(q * 100, 2), K)})
    ev.sort(key=lambda e: e["bc"])
    return ev


def build(sym, dv, rt, nw, stats):
    try: P = jz("data/prices/%s.json.gz" % sym)["rows"]
    except Exception: return []
    if len(P) < 5: return []
    ds = [r[0] for r in P]; cl = [r[4] for r in P]
    ev = events(sym, dv, rt)
    # events whose book-close dates are within 3 days act on the same ex-day: merge (bonus + right together)
    groups = []
    for e in ev:
        if groups and abs((D.date.fromisoformat(e["bc"]) - D.date.fromisoformat(groups[-1][-1]["bc"])).days) <= 3 and e["k"] != groups[-1][-1]["k"]:
            groups[-1].append(e)
        else:
            groups.append([e])
    out = []; used = -1
    for g in groups:
        bc = g[0]["bc"]
        if bc < ds[0] or bc > "9999": continue
        i0 = next((i for i, d in enumerate(ds) if d >= bc), None)
        if i0 is None: continue  # book close is in the future: nothing to adjust yet
        lab = " + ".join(e["lab"] for e in g)
        def expect(pc):
            p = pc
            for e in g:
                if e["k"] == "bonus": p = p / (1 + e["x"])
                else: p = (p + e["x"] * e["K"]) / (1 + e["x"])
            return p
        best = None
        for j in range(max(used + 1, i0 - 4, 1), min(len(P), i0 + 18)):
            pc = cl[j - 1]
            if not pc: continue
            f = expect(pc) / pc; ret = cl[j] / pc - 1
            e = 1 - f
            if e < 0.02: continue
            if ret < -e * 0.5:
                err = abs(ret + e)
                if best is None or err < best[0]: best = (err, j, f, e)
        how = None
        small = best is not None and best[3] < 0.08
        if best and best[0] <= max(0.03, best[3] * 0.3) and (not small or -1 <= best[1] - i0 <= 2):
            j = best[1]; how = "drop"
        else:
            j = min(i0 + OFFSET, len(P) - 1) if i0 + OFFSET < len(P) else None
            how = "rule" if j is not None else None
        if j is None or j <= used: continue
        pc = cl[j - 1]; f = expect(pc) / pc
        # NEPSE's own notice for this company on a nearby date overrides the estimated price
        for n in nw.get(sym, []):
            if abs((D.date.fromisoformat(n["d"]) - D.date.fromisoformat(ds[j])).days) <= 4 and n["prev"] > 0:
                stats.setdefault("cmp", []).append((how, abs((D.date.fromisoformat(n["d"]) - D.date.fromisoformat(ds[j])).days)))
                f = n["adj"] / n["prev"]; how = "news"; break
        if f >= 0.999 and how != "news": continue  # a right share priced above the market (or a bad price in the notice) gives no price drop: nothing to adjust
        used = j
        out.append([ds[j], round(f, 5), "+".join(sorted({e["k"] for e in g})), lab, how, bc, (g[0]["x"] if len(g) == 1 and g[0]["k"] == "bonus" else None)])
        stats[how] = stats.get(how, 0) + 1
        stats.setdefault("off", []).append(j - i0)
    return out


def main():
    dv = jz("data/div/all.json.gz")["rows"]
    rt = {}
    for r in jz("data/div/right.json.gz")["rows"]: rt.setdefault(r[0], []).append(r)
    nw = news(); rows = {}; stats = {}
    syms = sorted(set(dv) | set(rt))
    for s in syms:
        a = build(s, dv, rt, nw, stats)
        if a: rows[s] = a
    off = stats.pop("off", [])
    cmpd = stats.pop("cmp", [])
    print("estimate vs NEPSE notice date (within 1 day, total):", {h: (sum(1 for a, d in cmpd if a == h and d <= 1), sum(1 for a, d in cmpd if a == h)) for h in ("drop", "rule")})
    from collections import Counter
    c = Counter(off); stats["offsets"] = sorted(c.items())[:12]
    os.makedirs(OUT, exist_ok=True)
    meta = {"updated": time.strftime("%Y-%m-%d", time.gmtime()), "symbols": len(rows), "events": sum(len(v) for v in rows.values()), **{k: v for k, v in stats.items() if k != "offsets"}}
    with gzip.open(OUT + "/all.json.gz", "wt") as f: json.dump({"meta": meta, "rows": rows}, f, separators=(",", ":"))
    print(meta); print("offset ex-vs-bookclose (trading days):", stats["offsets"])


if __name__ == "__main__":
    main()
