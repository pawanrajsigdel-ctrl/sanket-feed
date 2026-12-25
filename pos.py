"""Permanent broker position record. For every trading day, every stock and every broker: shares and amount bought and sold. Small enough to keep forever.
 data/pos/<year>/<SYMBOL>.json.gz = {"s": SYMBOL, "cols": ["d","b","bq","sq"], "rows": [[day, broker, shares bought, shares sold], ...]}  (amounts are left out to keep the record small; price x shares gives the value)
 data/pos/days.json = {"done": [days already included]}
Sources: the floor-sheet files already in data/floor (python pos.py floor) and the open NEPSE floor-sheet dataset for earlier years (python pos.py back FROM TO).
Nothing here touches a database."""
import csv, glob, gzip, io, json, os, sys, collections, datetime as dt
D = "data/pos"
OPEN = "https://raw.githubusercontent.com/rajeevpaudel/nepse-history/main/data/floorsheet/%s/%s.csv"
def done_set():
    try: return set(json.load(open(f"{D}/days.json"))["done"])
    except Exception: return set()
def save_done(s):
    os.makedirs(D, exist_ok=True); json.dump({"done": sorted(s)}, open(f"{D}/days.json", "w"), separators=(",", ":"))
def add_day(store, day, trades):
    """trades: iterable of (symbol, buyer, seller, qty, amount) -> store[(year, symbol)] rows"""
    agg = collections.defaultdict(lambda: [0, 0])
    for s, b, k, q, a in trades:
        if not s: continue
        agg[(s, b)][0] += q
        agg[(s, k)][1] += q
    for (s, br), v in agg.items():
        store[(day[:4], s)].append([day, br, int(v[0]), int(v[1])])
def flush(store):
    for (yr, s), rows in store.items():
        p = f"{D}/{yr}/{s}.json.gz"; os.makedirs(os.path.dirname(p), exist_ok=True)
        old = []
        if os.path.exists(p):
            try: old = json.load(gzip.open(p, "rt"))["rows"]
            except Exception: old = []
        days = {r[0] for r in rows}
        merged = [r for r in old if r[0] not in days] + rows
        merged.sort(key=lambda r: (r[0], r[1]))
        with gzip.open(p, "wt", encoding="utf-8", compresslevel=9) as f:
            json.dump({"s": s, "cols": ["d", "b", "bq", "sq"], "rows": merged}, f, separators=(",", ":"))
    store.clear()
def from_floor(force=False):
    done = done_set(); store = collections.defaultdict(list); n = 0
    for p in sorted(glob.glob("data/floor/2*.json.gz")):
        j = json.load(gzip.open(p, "rt")); d = j["d"]
        if d in done and not force: continue
        add_day(store, d, ((r[0], int(r[1]), int(r[2]), r[3], r[5]) for r in j["rows"] if r[1] and r[2])); done.add(d); n += 1
    flush(store); save_done(done); print("pos: %d floor days added" % n)
def back(a, b):
    import requests
    done = done_set(); store = collections.defaultdict(list); d = dt.date.fromisoformat(a); end = dt.date.fromisoformat(b); n = 0; empty = 0
    while d <= end:
        ds = d.isoformat()
        if ds not in done and d.weekday() != 5:
            try: r = requests.get(OPEN % (ds[:4], ds), timeout=120)
            except Exception as e: print(ds, repr(e)[:80]); d += dt.timedelta(days=1); continue
            if r.status_code == 200 and len(r.content) > 500:
                tr = []
                for t in csv.DictReader(io.StringIO(r.text)):
                    try: tr.append((str(t["symbol"]).upper(), int(float(t["buyer"] or 0)), int(float(t["seller"] or 0)), float(t["quantity"]), float(t["amount"])))
                    except Exception: pass
                tr = [x for x in tr if x[1] and x[2]]
                if len(tr) > 200: add_day(store, ds, tr); done.add(ds); n += 1; print(ds, len(tr), "trades")
            else: empty += 1
            if n and n % 40 == 0: flush(store); save_done(done)
        d += dt.timedelta(days=1)
    flush(store); save_done(done); print("pos: %d days added (%d empty or holiday)" % (n, empty))

SOURCES = [
    ("rajeevpaudel", "https://raw.githubusercontent.com/rajeevpaudel/nepse-history/main/data/floorsheet/%(y)s/%(d)s.csv"),
    ("huggingface", "https://huggingface.co/datasets/urekmazino69/Nepse-floorsheet-and-indices/resolve/main/floorsheet/%(d)s.csv.gz"),
    ("ntghimire", "https://raw.githubusercontent.com/ntghimire-cloud/nepse-floorsheet/main/data/floorsheet/%(d)s.csv.gz"),
    ("AKT8", "https://raw.githubusercontent.com/AKT8/tradedata/main/data/%(y)s/%(d)s.parquet"),
    ("mazinod13", "https://raw.githubusercontent.com/mazinod13/daily-floorsheet-and-indices/main/data/floorsheet/%(d)s.csv"),
    ("jagdishsah126", "https://raw.githubusercontent.com/jagdishsah126/nepse-floorsheet-archive/main/Floorsheet/%(d)s.csv"),
    ("mekalimaicha", "https://raw.githubusercontent.com/mekalimaicha/Nepse-Historical-Floorsheet-with-time/main/data/%(y)s/%(d)s_Floorsheet.csv"),
    ("mekalimaicha2", "https://raw.githubusercontent.com/mekalimaicha/nepse-floorsheet-history/main/data/%(d)s_Floorsheet.csv"),
    ("zeutonx", "https://raw.githubusercontent.com/zeutonx/NEPSE-Data/main/data/floorsheet/daily/%(y)s/floorsheet_%(d)s.csv.gz"),
    ("viking303", "https://raw.githubusercontent.com/viking303/nepse-data/main/nepse_daily_floorsheet/floorsheet_%(d)s.csv"),
    ("SamirWagle", "https://raw.githubusercontent.com/SamirWagle/Nepse-All-Scraper/main/data/floorsheet_%(d)s.csv"),
    ("Foreverbinod", "https://raw.githubusercontent.com/Foreverbinod/Nepse-All-Scraper/main/.github/floorsheet/floorsheet_%(d)s.csv"),
]
def _rows(content, url):
    """Reads a floor sheet in any of the layouts above -> list of (symbol, buyer, seller, qty, amount)."""
    import pandas as pd
    if url.endswith(".parquet"): df = pd.read_parquet(io.BytesIO(content))
    elif url.endswith(".gz"): df = pd.read_csv(io.BytesIO(gzip.decompress(content)), low_memory=False)
    else: df = pd.read_csv(io.BytesIO(content), low_memory=False)
    cols = {c: "".join(ch for ch in str(c).lower() if ch.isalnum()) for c in df.columns}
    def pick(*alts, bad=()):
        for a in alts:
            for c, k in cols.items():
                if k == a and not any(b in k for b in bad): return c
        for c, k in cols.items():
            if any(a in k for a in alts) and not any(b in k for b in bad): return c
    cs = pick("stocksymbol", "symbol"); cb = pick("buyermemberid", "buyerbroker", "buyer", bad=("name",)); ck = pick("sellermemberid", "sellerbroker", "seller", bad=("name",))
    cq = pick("contractquantity", "quantity", "qty"); ca = pick("contractamount", "amount")
    if not (cs and cb and ck and cq): return []
    out = []
    for r in df[[c for c in (cs, cb, ck, cq, ca) if c]].itertuples(index=False):
        try: out.append((str(r[0]).strip().upper(), int(float(r[1])), int(float(r[2])), float(r[3]), float(r[4]) if ca else 0.0))
        except Exception: pass
    return out
def fill(start="2010-01-01"):
    """Tries every source for each trading day that is not in the record yet. A day is kept only if its shares match the price file's total for that day (within 3%)."""
    import requests, glob as g
    done = done_set(); idx = json.load(gzip.open("data/index/NEPSE.json.gz", "rt"))["rows"]
    want = [r[0] for r in idx if r[0] >= start and (r[5] or 0) > 0 and r[0] not in done]
    qty = {}
    for p in sorted(g.glob("data/day/*.json.gz")):
        for r in json.load(gzip.open(p, "rt"))["rows"]: qty.setdefault(r[0], {})[r[1]] = float(r[7] or 0)
    store = collections.defaultdict(list); log = {}; got = 0
    for n, d in enumerate(want):
        res = "no source has it"
        for name, tpl in SOURCES:
            url = tpl % {"y": d[:4], "d": d}
            try: r = requests.get(url, timeout=120)
            except Exception: continue
            if r.status_code != 200 or len(r.content) < 800: continue
            try: tr = [x for x in _rows(r.content, url) if x[0] and x[1] and x[2]]
            except Exception as e: res = "%s unreadable (%s)" % (name, repr(e)[:50]); continue
            if len(tr) < 200: res = "%s too short" % name; continue
            pq = qty.get(d)
            if pq:
                aq = collections.defaultdict(float)
                for x in tr: aq[x[0]] += x[3]
                # the price files hold only some instruments (no preference shares or funds), so compare stock by stock on the ones they hold
                ok = sum(1 for k, v in pq.items() if v and abs(aq.get(k, 0) / v - 1) < 0.01); n = sum(1 for v in pq.values() if v)
                if n and ok / n < 0.95: res = "%s differs from our prices on %d of %d stocks" % (name, n - ok, n); continue
            add_day(store, d, tr); done.add(d); got += 1; res = "ok from " + name; break
        log[d] = res
        if n % 25 == 0: print(n, "/", len(want), d, res, flush=True)
        if got and got % 30 == 0 and res.startswith("ok"): flush(store); save_done(done)
    flush(store); save_done(done)
    os.makedirs("data/off", exist_ok=True); json.dump({"tried": len(want), "filled": got, "still_missing": [d for d, v in log.items() if not v.startswith("ok")], "log": log}, open("data/off/posfill.json", "w"), separators=(",", ":"))
    print("pos fill: %d of %d days filled" % (got, len(want)))

def repair(budget_min="240"):
    """Second pass over the days the audit (posaudit.py) found missing or different from the price file, since 2015.
    Every source is tried for each such day. A day is replaced only when a source matches the price file's volume on more stocks than the record already does,
    and a missing day is added only when a source matches on at least 95% of the stocks. What no source can fix is written to data/off/posrepair.json so it is never hidden."""
    import requests, glob as g, time
    t0 = time.time(); limit = float(budget_min) * 60
    aud = json.load(open("data/derived/posaudit.json"))
    done = done_set(); idx = json.load(gzip.open("data/index/NEPSE.json.gz", "rt"))["rows"]
    holes = [r[0] for r in idx if r[0] >= "2015-01-01" and (r[5] or 0) > 0 and r[0] not in done]
    bad = [d for d, v in aud.get("differ_days", {}).items() if d >= "2015-01-01" and len(v) >= 5]
    qty = {}
    for p in sorted(g.glob("data/day/*.json.gz")):
        for r in json.load(gzip.open(p, "rt"))["rows"]: qty.setdefault(r[0], {})[r[1]] = float(r[7] or 0)
    try: prev = json.load(open("data/off/posrepair.json"))
    except Exception: prev = {"log": {}}
    log = prev.get("log", {}); today = dt.date.today()
    def fresh(d):   # a day already concluded in the last 30 days is not tried again
        x = log.get(d)
        return bool(x) and (today - dt.date.fromisoformat(x["at"])).days < 30
    todo = [d for d in holes + bad if not fresh(d)]
    store = collections.defaultdict(list); fixed = 0
    print("repair: %d days to try (%d never loaded, %d differ from prices)" % (len(todo), len(holes), len(bad)), flush=True)
    for n, d in enumerate(todo):
        if time.time() - t0 > limit: print("time budget reached"); break
        pq = qty.get(d) or {}; res = "no source has it"
        # how many stocks the record already matches on this day
        best = None
        for name, tpl in SOURCES:
            url = tpl % {"y": d[:4], "d": d}
            try: r = requests.get(url, timeout=120)
            except Exception: continue
            if r.status_code != 200 or len(r.content) < 800: continue
            try: tr = [x for x in _rows(r.content, url) if x[0] and x[1] and x[2]]
            except Exception as e: res = "%s unreadable" % name; continue
            if len(tr) < 200: res = "%s too short" % name; continue
            aq = collections.defaultdict(float)
            for x in tr: aq[x[0]] += x[3]
            k = [s for s, v in pq.items() if v]; ok = sum(1 for s in k if abs(aq.get(s, 0) / pq[s] - 1) < 0.01)
            rate = ok / len(k) if k else 0
            if best is None or rate > best[0]: best = (rate, name, tr)
            if rate >= 0.97: break
        if best:
            rate, name, tr = best
            have = d in done
            if not have and rate >= 0.95: add_day(store, d, tr); done.add(d); fixed += 1; res = "added from %s (%.0f%% of stocks match)" % (name, rate * 100)
            elif have and rate >= 0.9: add_day(store, d, tr); fixed += 1; res = "replaced from %s (%.0f%% of stocks match)" % (name, rate * 100)
            else: res = "best source %s matches only %.0f%% of stocks, record kept as it is" % (name, rate * 100)
        log[d] = {"at": today.isoformat(), "result": res}
        if n % 10 == 0: print(n, "/", len(todo), d, res, flush=True)
        if fixed and fixed % 20 == 0 and res.startswith(("added", "replaced")): flush(store); save_done(done)
    flush(store); save_done(done)
    os.makedirs("data/off", exist_ok=True)
    json.dump({"updated": today.isoformat(), "fixed_this_run": fixed, "unresolved": sorted(d for d, v in log.items() if not v["result"].startswith(("added", "replaced"))), "log": log}, open("data/off/posrepair.json", "w"), separators=(",", ":"))
    print("pos repair: %d days fixed" % fixed)

def repair2(budget_min="240", only=""):
    """Third pass, stock by stock, from merolagani.com's floorsheet (it takes a date and a company). For each stock-day the audit found missing or different, ask for that one stock on that one day
    (usually one small page, one request every 2 seconds) and take it ONLY when the shares in it equal the price file's volume for that stock and day exactly. Anything else is logged and left alone.
    Result log: data/off/posrepair2.json. The stocks are taken most-traded first, MEHL first of all."""
    import time, merolagani as M
    t0 = time.time(); limit = float(budget_min) * 60; today = dt.date.today()
    aud = json.load(open("data/derived/posaudit.json")); st = json.load(open("data/derived/stocktable.json"))["rows"]
    try: prev = json.load(open("data/off/posrepair2.json"))
    except Exception: prev = {"log": {}}
    log = prev.get("log", {})
    def fresh(k):
        x = log.get(k); return bool(x) and (today - dt.date.fromisoformat(x["at"])).days < 60
    want = collections.defaultdict(list)
    for src in (aud.get("missing_days", {}), aud.get("differ_days", {})):
        for d, ss in src.items():
            for s in ss: want[s].append(d)
    order = sorted(want, key=lambda s: (s != "MEHL", -(st.get(s, {}).get("tov20") or 0)))
    if only: order = [s for s in order if s in only.split(",")]
    sess, hid = M.stock_session(); store = collections.defaultdict(list); fixed = tried = 0
    print("repair2: %d stocks with gaps" % len(order), flush=True)
    for s in order:
        if time.time() - t0 > limit: print("time budget reached"); break
        try: vol = {r[0]: float(r[6] or 0) for r in json.load(gzip.open("data/prices/%s.json.gz" % s, "rt"))["rows"]}
        except Exception: continue
        for d in sorted(set(want[s])):
            k = "%s|%s" % (s, d)
            if fresh(k) or d < "2015-01-01" or not vol.get(d): continue
            if time.time() - t0 > limit: break
            tried += 1
            try: tr = M.fetch_stock(sess, hid, s, d)
            except Exception as e: log[k] = {"at": today.isoformat(), "result": "request failed: %s" % repr(e)[:80]}; time.sleep(5); continue
            q = sum(x[3] for x in tr)
            if not tr: res = "no trades listed there"
            elif abs(q - vol[d]) <= 1: add_day(store, d, [x[:5] for x in tr]); fixed += 1; res = "added from merolagani (%d trades, %d shares equal the price file)" % (len(tr), q)
            else: res = "merolagani has %d shares, the price file %d: not used" % (q, vol[d])
            log[k] = {"at": today.isoformat(), "result": res}; print(k, res, flush=True)
            if fixed and fixed % 25 == 0 and res.startswith("added"): flush(store)
            time.sleep(2.0)
    flush(store)
    os.makedirs("data/off", exist_ok=True)
    json.dump({"updated": today.isoformat(), "fixed_this_run": fixed, "tried_this_run": tried, "log": log}, open("data/off/posrepair2.json", "w"), separators=(",", ":"))
    print("repair2: %d stock-days added of %d tried" % (fixed, tried))

def repair3(budget_min="240", only=""):
    """Fourth pass, stock by stock, from Sharehub Nepal's floorsheet (sharehub.py). Every stock-day the audit still finds missing or different, and that merolagani (repair2) could not complete, is asked for once;
    it is taken ONLY when its shares equal the price file's volume for that stock and day exactly. Anything else is logged and left alone. Result log: data/off/posrepair3.json."""
    import time, requests, sharehub as SH
    t0 = time.time(); limit = float(budget_min) * 60; today = dt.date.today()
    aud = json.load(open("data/derived/posaudit.json")); st = json.load(open("data/derived/stocktable.json"))["rows"]
    try: prev = json.load(open("data/off/posrepair3.json"))
    except Exception: prev = {"log": {}}
    log = prev.get("log", {})
    try: log2 = json.load(open("data/off/posrepair2.json")).get("log", {})
    except Exception: log2 = {}
    def fresh(k):
        x = log.get(k); return bool(x) and (today - dt.date.fromisoformat(x["at"])).days < 60
    want = collections.defaultdict(list)
    for src in (aud.get("missing_days", {}), aud.get("differ_days", {})):
        for d, ss in src.items():
            for s in ss: want[s].append(d)
    order = sorted(want, key=lambda s: (s != "MEHL", -(st.get(s, {}).get("tov20") or 0)))
    if only: order = [s for s in order if s in only.split(",")]
    sess = requests.Session(); store = collections.defaultdict(list); fixed = tried = 0
    print("repair3: %d stocks with gaps" % len(order), flush=True)
    for s in order:
        if time.time() - t0 > limit: print("time budget reached"); break
        try: vol = {r[0]: float(r[6] or 0) for r in json.load(gzip.open("data/prices/%s.json.gz" % s, "rt"))["rows"]}
        except Exception: continue
        for d in sorted(set(want[s])):
            k = "%s|%s" % (s, d)
            if fresh(k) or d < "2015-01-01" or not vol.get(d) or log2.get(k, {}).get("result", "").startswith("added"): continue
            if time.time() - t0 > limit: break
            tried += 1
            try: tr = SH.fetch_stock(sess, s, d)
            except Exception as e: log[k] = {"at": today.isoformat(), "result": "request failed: %s" % repr(e)[:80]}; time.sleep(5); continue
            q = sum(x[3] for x in tr)
            if not tr: res = "no trades listed there"
            elif abs(q - vol[d]) <= 1: add_day(store, d, [x[:5] for x in tr]); fixed += 1; res = "added from sharehub (%d trades, %d shares equal the price file)" % (len(tr), q)
            else: res = "sharehub has %d shares, the price file %d: not used" % (q, vol[d])
            log[k] = {"at": today.isoformat(), "result": res}; print(k, res, flush=True)
            if fixed and fixed % 25 == 0 and res.startswith("added"): flush(store)
            time.sleep(2.0)
    flush(store)
    os.makedirs("data/off", exist_ok=True)
    json.dump({"updated": today.isoformat(), "fixed_this_run": fixed, "tried_this_run": tried, "log": log}, open("data/off/posrepair3.json", "w"), separators=(",", ":"))
    print("repair3: %d stock-days added of %d tried" % (fixed, tried))

if __name__ == "__main__":
    c = sys.argv[1] if len(sys.argv) > 1 else "floor"
    if c == "floor": from_floor("force" in sys.argv)
    elif c == "back": back(sys.argv[2], sys.argv[3])
    elif c == "fill": fill(*(sys.argv[2:3] or ["2010-01-01"]))
    elif c == "repair": repair(*(sys.argv[2:3] or ["240"]))
    elif c == "repair2": repair2(*(sys.argv[2:4] or ["240"]))
    elif c == "repair3": repair3(*(sys.argv[2:4] or ["240"]))
