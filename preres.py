"""The pre-open RESULT, from real trades. NEPSE matches the pre-open orders at 10:45 and those matches appear on the floor sheet stamped before 11:00.
This reads them (no website needed), adds the previous close, and saves one small file per day: data/preopen/res/<day>.json (+ index.json).
  python preres.py            build every day in data/floor that has no result file yet
  python preres.py all        rebuild every day
Also used by preopen.py live (build(day, rows) with rows from NEPSE's floor sheet right after 10:45)."""
import glob, gzip, json, os, sys
OUT = "data/preopen/res"


def prev_close(sym, day, cache={}):
    if sym not in cache:
        try:
            cache[sym] = json.load(gzip.open("data/prices/%s.json.gz" % sym))["rows"]
        except Exception:
            cache[sym] = []
    last = None
    for r in cache[sym]:
        if r[0] < day:
            last = r[4]
        else:
            break
    return last


def build(day, trades):
    """trades: [(symbol, buyer, seller, qty, rate, amount, time)] — only those stamped before 11:00 are used."""
    by = {}
    for s, b, se, q, rate, amt, t in trades:
        if not t or str(t)[:8] >= "11:00:00":
            continue
        a = by.setdefault(s, {"s": s, "q": 0.0, "a": 0.0, "n": 0, "hi": 0.0, "lo": 1e18, "bb": {}, "sb": {}, "t": str(t)[:5]})
        a["q"] += q; a["a"] += amt; a["n"] += 1; a["hi"] = max(a["hi"], rate); a["lo"] = min(a["lo"], rate)
        if b:
            a["bb"][b] = a["bb"].get(b, 0) + q
        if se:
            a["sb"][se] = a["sb"].get(se, 0) + q
    stocks = []
    for s, a in by.items():
        pc = prev_close(s, day)
        p = round(a["a"] / a["q"], 2) if a["q"] else 0
        top = lambda d: [[int(k), round(v)] for k, v in sorted(d.items(), key=lambda x: -x[1])[:3]]
        stocks.append({"s": s, "q": round(a["q"]), "a": round(a["a"]), "n": a["n"], "p": p, "prev": pc, "gap": round((p / pc - 1) * 100, 2) if pc and p else None,
                       "bb": top(a["bb"]), "sb": top(a["sb"]), "bn": len(a["bb"]), "sn": len(a["sb"]), "t": a["t"]})
    stocks.sort(key=lambda x: -x["a"])
    up = sum(1 for x in stocks if (x["gap"] or 0) > 0.05); dn = sum(1 for x in stocks if (x["gap"] or 0) < -0.05)
    return {"day": day, "stocks": len(stocks), "trades": sum(x["n"] for x in stocks), "q": sum(x["q"] for x in stocks), "a": sum(x["a"] for x in stocks), "up": up, "down": dn, "rows": stocks}


def save(res):
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open("%s/%s.json" % (OUT, res["day"]), "w"), separators=(",", ":"))
    days = sorted({os.path.basename(f)[:10] for f in glob.glob(OUT + "/2*.json")}, reverse=True)[:400]
    json.dump(days, open(OUT + "/index.json", "w"))


if __name__ == "__main__":
    force = len(sys.argv) > 1 and sys.argv[1] == "all"
    for f in sorted(glob.glob("data/floor/2*.json.gz")):
        day = os.path.basename(f)[:10]
        have = "%s/%s.json" % (OUT, day)
        if not force and os.path.exists(have):
            try:
                if any(r["bn"] for r in json.load(open(have))["rows"]):
                    continue  # already has brokers; a live copy taken at 10:46 has none (NEPSE shows brokers only after the close), so that one is rebuilt from the archive
            except Exception:
                pass
        j = json.load(gzip.open(f)); c = j["cols"]; ix = {k: c.index(k) for k in ("symbol", "buyer", "seller", "qty", "rate", "amount", "time")}
        rows = [(r[ix["symbol"]], int(r[ix["buyer"]]), int(r[ix["seller"]]), float(r[ix["qty"]]), float(r[ix["rate"]]), float(r[ix["amount"]]), r[ix["time"]]) for r in j["rows"]]
        res = build(day, rows)
        if not res["trades"]:
            continue  # older backfilled days carry no trade times
        save(res)
        print(day, res["stocks"], "stocks", res["trades"], "trades, up", res["up"], "down", res["down"])
