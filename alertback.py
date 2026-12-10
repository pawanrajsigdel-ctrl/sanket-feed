"""Track record of the broker alerts: the same alerts.py rules are re-run on past days (using only what was known up to each day), the 12 biggest alerts of each kind are kept as the page would have shown them,
and what the stock did over the next 10 trading days (bonus and right adjusted) is measured against every stock on the same days.
Written to data/off/alertrecord.json. A record of the past, not a forecast."""
import glob, json, os, re, statistics, sys, datetime as dt
import alerts as A

FWD, STEP, SPAN, MINN = 10, 3, 330, 20


def stat(v):
    if len(v) < MINN:
        return [len(v), None, None]
    return [len(v), round(100 * sum(1 for x in v if x > 0) / len(v), 1), round(statistics.median(v), 2)]


def main():
    syms = sorted(s for s in (os.path.basename(f)[:-8] for f in glob.glob("data/story/*.json.gz") if not f.endswith("index.json")) if not re.search(r"\d|PO$|P$", s))
    rec, base, last = {}, [], ""
    for n, s in enumerate(syms):
        days = A.load(s)
        if len(days) < A.WIN + 10 + FWD:
            continue
        F = [A.fac(s, d["d"]) for d in days]
        px = [(d.get("close") or d.get("vwap") or 0) * F[i] for i, d in enumerate(days)]
        last = max(last, days[-1]["d"])
        for i in range(len(days) - FWD - 1, max(A.WIN + 10, len(days) - SPAN), -STEP):
            if not px[i] or not px[i + FWD]:
                continue
            r = (px[i + FWD] / px[i] - 1) * 100
            base.append(r)
            for it in A.analyse(s, days[: i + 1]):
                it["r"] = r; it["day"] = days[i]["d"]
                rec.setdefault((days[i]["d"], it["k"]), []).append(it)
    kinds = {}
    for (d, k), L in rec.items():
        for it in sorted(L, key=lambda x: -x["val"])[:12]:
            c = it.get("chg")
            g = kinds.setdefault(k, {"all": [], "strength": [], "fall": [], "above": [], "below": []})
            g["all"].append(it["r"])
            if c is not None and c >= 5: g["strength"].append(it["r"])
            if c is not None and c <= -5: g["fall"].append(it["r"])
            if it.get("pnl") is not None: g["above" if it["pnl"] >= 0 else "below"].append(it["r"])
    out = {"asof": last, "fwd": FWD, "win": A.WIN, "step": STEP, "span": SPAN, "min": MINN, "base": stat(base), "kinds": {k: {t: stat(v) for t, v in g.items()} for k, g in kinds.items()},
           "rule": "Alerts re-run on every %dth trading day of the last %d, using only data up to that day; the 12 biggest of each kind; result = price %d trading days later (bonus and right adjusted)." % (STEP, SPAN, FWD)}
    os.makedirs("data/off", exist_ok=True)
    json.dump(out, open("data/off/alertrecord.json", "w"), separators=(",", ":"))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
