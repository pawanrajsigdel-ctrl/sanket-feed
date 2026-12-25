"""NEPSE feed: reads market data with the open-source NepseUnofficialApi library and posts it to the Techtara API.

Setup (once, on a computer or server that can reach nepalstock.com; running it in Nepal is fastest):
    pip install git+https://github.com/basic-bgnr/NepseUnofficialApi requests
    set NP_API=https://api.techtara.com.np   (your API address)
    set NP_KEY=the same value you gave:  npx wrangler secret put NEPSE_INGEST_KEY

Commands:
    python feed.py probe             prints what the library returns, so field names can be checked first
    python feed.py live              every 3 seconds during market hours (set NP_EVERY to change): only changed prices are sent
    python feed.py close             after 15:00: today's prices, index, brokers, floorsheet totals, depth, then analysis
    python feed.py auto              does everything by itself every day: live, then close, then history
    python feed.py longhistory       ten years of month-by-month prices for the pattern finder (public dataset)
    python feed.py history           one-time: price history of every stock back to 2020 (takes a while)

The library is unofficial and NEPSE can change its site at any time, so every field is read through pick(), which tries the
usual names. Run `probe` first; if a field shows None, tell me what probe printed and I will map it.
"""
import os, sys, time, json, threading, traceback, datetime as dt
import requests

API = os.environ.get("NP_API", "").rstrip("/")
KEY = os.environ.get("NP_KEY", "")
if not API or not KEY:
    sys.exit("Set NP_API and NP_KEY first.")

try:
    from nepse import Nepse
except Exception as e:  # pragma: no cover
    sys.exit("Install the library first: pip install git+https://github.com/basic-bgnr/NepseUnofficialApi  (%s)" % e)

nepse = Nepse()
nepse.setTLSVerification(False)  # NEPSE's certificate chain is incomplete
try:  # a stuck connection must fail in seconds, not hang for a minute
    import httpx
    nepse.client.timeout = httpx.Timeout(12.0, connect=6.0)
except Exception:
    pass


def pick(row, *names, default=None):
    for n in names:
        if n in row and row[n] not in (None, ""):
            return row[n]
    return default


def num(v):
    try:
        return float(v)
    except Exception:
        return 0.0


class Budget(Exception):
    pass


def send(kind, **body):
    body["kind"] = kind
    # Every run may write only so many rows to the database (a row costs about three writes with its indexes). This keeps one job, or several in a day, far under the free daily limit.
    if kind in ("floor", "history", "prices", "monthly", "fund", "events", "quarters", "mfnav"):
        n_rows = len(body.get("rows") or [])
        # The day's floorsheet is saved once and must arrive whole (its last batch marks the day as done); counting it with the other jobs cut it short, so the next try rewrote it from the start.
        if kind == "floor":
            floor_rows[0] += n_rows
            over = floor_rows[0] > FLOOR_ROW_CAP
        else:
            run_rows[0] += n_rows
            over = run_rows[0] > RUN_ROW_CAP
        if over:
            print("  ! row cap for this run (%d rows) reached: the rest is saved in the repository only" % RUN_ROW_CAP)
            try:
                import archive
                archive.save(kind, body)
            except Exception as e:
                print("  ! archive:", repr(e))
            raise Budget()
    try:
        import archive
        archive.save(kind, body)   # a free copy in this repository first, so a blocked database never loses a record
    except Exception as e:
        print("  ! archive:", repr(e))
    for attempt in range(3):  # a dropped connection or a 5xx is tried again
        try:
            r = requests.post(API + "/api/np/ingest", headers={"x-np-key": KEY}, json=body, timeout=30)
        except Exception as e:
            print("  ! %s network: %r (try %d)" % (kind, e, attempt + 1))
            time.sleep(2)
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 429 and "budget" in r.text:
            raise Budget()
        print("  !", kind, r.status_code, r.text[:120])
        if r.status_code < 500:
            return None
        time.sleep(2)
    return None


DEPTH_ON = False
AUTO = False


def now_np():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=5, minutes=45)


def market_open():
    n = now_np()
    return n.weekday() in (0, 1, 2, 3, 4) and dt.time(10, 55) <= n.time() <= dt.time(15, 5)  # Monday to Friday


def sectors():
    out = {}
    try:
        for c in nepse.getCompanyList():
            if str(pick(c, "status", default="A")) != "A":
                continue
            out[str(pick(c, "symbol", "stockSymbol", default="")).upper()] = (pick(c, "securityName", "companyName", default=""), pick(c, "sectorName", default=""))
    except Exception as e:
        print("company list failed:", e)
    return out


def push_symbols():
    rows = [{"symbol": s, "name": v[0], "sector": v[1]} for s, v in sectors().items() if s]
    for i in range(0, len(rows), 400):
        send("symbols", rows=rows[i:i + 400])
    print("symbols:", len(rows))


def live_raw():
    """The live-market list straight from NEPSE. The library may keep a short-lived copy of getLiveMarket, so go around it when possible."""
    try:
        return nepse.requestGETAPI(url=nepse.api_end_points["live_market_url"]) or []
    except Exception:
        return nepse.getLiveMarket() or []


def newest(data):
    return max((str(pick(r, "lastUpdatedDateTime", default="")) for r in data), default="")


last_stamp = [""]


run_rows = [0]
floor_rows = [0]
FLOOR_ROW_CAP = int(os.environ.get("NP_FLOOR_ROWS", "5500"))
RUN_ROW_CAP = int(os.environ.get("NP_RUN_ROWS", "4000"))


def trade_day():
    """The trading day the data on NEPSE's site belongs to: today on a weekday, otherwise the Friday before (NEPSE keeps serving the last session over the weekend). NP_DAY overrides it."""
    o = os.environ.get("NP_DAY", "").strip()
    if o:
        return o
    n = now_np()
    back = {5: 1, 6: 2}.get(n.weekday(), 0)   # Saturday -> Friday, Sunday -> Friday
    return (n - dt.timedelta(days=back)).strftime("%Y-%m-%d")


def today_rows():
    data = live_raw()
    last_stamp[0] = newest(data)
    rows = []
    for r in data:
        s = str(pick(r, "symbol", default="")).upper()
        c = num(pick(r, "lastTradedPrice", "closePrice"))
        if not s or c <= 0:
            continue
        rows.append({"symbol": s, "o": num(pick(r, "openPrice")), "h": num(pick(r, "highPrice")), "l": num(pick(r, "lowPrice")), "c": c,
                     "prev": num(pick(r, "previousClose")), "v": num(pick(r, "totalTradeQuantity")), "t": num(pick(r, "totalTradeValue")),
                     "trades": int(num(pick(r, "totalTrades", "totalTrade", "noOfTrades"))), "chg": num(pick(r, "percentageChange"))})
    return rows


def cmd_probe():
    start = (now_np() - dt.timedelta(days=20)).strftime("%Y-%m-%d")
    end = now_np().strftime("%Y-%m-%d")
    long_start = (now_np() - dt.timedelta(days=365 * 3)).strftime("%Y-%m-%d")
    last_day = (now_np() - dt.timedelta(days=1)).strftime("%Y-%m-%d")
    tests = (("history 3 years NABIL (paging info)", lambda: {k: (v if k != "content" else "%d rows" % len(v)) for k, v in nepse.getCompanyPriceVolumeHistory("NABIL", long_start, end).items()}),
             ("floorsheet NABIL", lambda: nepse.getFloorSheetOf("NABIL")),
             ("floorsheet NABIL for a date", lambda: nepse.getFloorSheetOf("NABIL", last_day)),
             ("depth NABIL", lambda: nepse.getSymbolMarketDepth("NABIL")))
    for label, fn in tests:
        try:
            d = fn()
            sample = d[0] if isinstance(d, list) and d else d
            print("\n==", label, "->", type(d).__name__, len(d) if hasattr(d, "__len__") else "")
            print(json.dumps(sample, default=str)[:900])
        except Exception as e:
            print("\n==", label, "FAILED:", repr(e))
            traceback.print_exc(limit=3)
    for name in ("getSummary", "getCompanyList"):
        try:
            d = getattr(nepse, name)()
            print("\n==", name, "->", type(d).__name__, len(d) if hasattr(d, "__len__") else "")
        except Exception as e:
            print("\n==", name, "FAILED:", repr(e))


def cmd_fresh():
    """Asks for the live market 6 times, 2 seconds apart, and shows whether each answer is new."""
    for i in range(6):
        t0 = time.time()
        a = live_raw()
        t1 = time.time() - t0
        t0 = time.time()
        b = nepse.getLiveMarket() or []
        print("raw: %.2fs newest %s | library: %.2fs newest %s | turnover raw %.0f" % (t1, newest(a)[11:23], time.time() - t0, newest(b)[11:23], sum(num(pick(r, "totalTradeValue")) for r in a)))
        time.sleep(2)


def cmd_floor():
    """Tries the whole-market floorsheet once (can take a minute) and prints the shape of one trade."""
    try:
        t0 = time.time()
        d = nepse.getFloorSheet()
        print("floorsheet:", type(d).__name__, len(d), "rows in %.0fs" % (time.time() - t0))
        print(json.dumps(d[0] if d else None, default=str)[:900])
    except Exception as e:
        print("floorsheet FAILED:", repr(e))
        traceback.print_exc(limit=4)


def depth_loop(symbols_fn):
    """Market depth (buy and sell queues) for the busiest stocks, in its own thread with its own connection."""
    n2 = Nepse()
    n2.setTLSVerification(False)
    while True:
        try:
            if market_open():
                for s in symbols_fn():
                    d = n2.getSymbolMarketDepth(s) or {}
                    md = d.get("marketDepth", {})
                    side = lambda rows: [{"p": num(x.get("orderBookOrderPrice")), "q": num(x.get("quantity")), "o": num(x.get("orderCount"))} for x in rows or []]
                    send("depth", symbol=s, bids=side(md.get("buyMarketDepthList")), asks=side(md.get("sellMarketDepthList")))
        except Exception as e:
            print("depth failed:", repr(e))
        time.sleep(120)


TAPE = {"seen": set(), "first": True, "sig": ""}
BIG_AMOUNT = float(os.environ.get("NP_BIG", "2500000"))   # a single trade of Rs 25 lakh or more is a "big print"


def tape_build(sheet, state):
    """Reads the whole day's trades and returns (new big trades, sliced-order alerts).
    NEPSE hides the broker numbers until the close, so this works only from size, price and order:
      * big print = one trade of Rs 25 lakh or more, or one that is 10 times the stock's usual trade size
      * slice alert = the same quantity traded again and again in one stock (a big order cut into equal pieces), with the price direction of those pieces
    After the close the same trades are matched to their brokers from the floorsheet archive."""
    by = {}
    for t in sheet:
        s = str(pick(t, "stockSymbol", "symbol", default="")).upper()
        if not s:
            continue
        by.setdefault(s, []).append((str(pick(t, "contractId", "id", default="")), num(pick(t, "contractQuantity")), num(pick(t, "contractRate")), num(pick(t, "contractAmount")), hhmmss(pick(t, "tradeTime", "contractTime", default=""))))
    prints, alerts = [], []
    for s, tr in by.items():
        tr.sort(key=lambda x: int(x[0]) if x[0].isdigit() else 0)
        qs = sorted(x[1] for x in tr)
        usual = qs[len(qs) // 2] if len(tr) >= 20 else 0
        prev = None
        dirs = []
        for (i, q, r, a, tm) in tr:
            d = 0 if prev is None else (1 if r > prev else -1 if r < prev else 0)
            dirs.append(d)
            prev = r
            if i and i not in state["seen"] and (a >= BIG_AMOUNT or (usual and q >= usual * 10 and a >= 500000)):
                prints.append({"s": s, "id": i, "t": tm, "q": q, "p": r, "a": round(a), "d": d})
        # equal-sized pieces
        same = {}
        for k, (i, q, r, a, tm) in enumerate(tr):
            if q > 0:
                same.setdefault(q, []).append((k, r, a, tm))
        day_q = sum(x[1] for x in tr) or 1
        for q, lst in same.items():
            if len(lst) >= 6 and q * len(lst) >= day_q * 0.05 and sum(x[2] for x in lst) >= 2000000:
                ups = sum(1 for x in lst if dirs[x[0]] > 0)
                downs = sum(1 for x in lst if dirs[x[0]] < 0)
                lean = "up" if ups >= downs * 1.5 and ups > 0 else "down" if downs >= ups * 1.5 and downs > 0 else "mixed"
                alerts.append({"s": s, "k": "slice", "n": len(lst), "q": q, "tot": int(q * len(lst)), "p": round(sum(x[1] for x in lst) / len(lst), 1), "from": lst[0][3], "to": lst[-1][3], "lean": lean, "a": round(sum(x[2] for x in lst))})
    for t in sheet:
        i = str(pick(t, "contractId", "id", default=""))
        if i:
            state["seen"].add(i)
    alerts.sort(key=lambda x: -x["a"])
    prints.sort(key=lambda x: -x["a"])
    if state["first"]:           # the first look at a day already under way: only its biggest trades so far
        prints = prints[:40]
        state["first"] = False
    return prints[:120], alerts[:40]


LIVE = {"at": 0.0}


def publish_live_floor(sheet, every=150):
    """Puts today's trades so far where the website can read them, without the database: one small file per stock (data/live: floor/<SYMBOL>.json) plus the newest trades of the whole market,
    on a separate branch called `live` that is replaced (force-pushed as a single commit) every few minutes, so the repository does not grow. During the session NEPSE hides the buyer and seller,
    so those are 0; after the close the saved day (data/floor) has the same contract numbers with the brokers filled in, and the website switches to it by itself."""
    tok, repo = os.environ.get("GITHUB_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not tok or not repo or not sheet or time.time() - LIVE["at"] < every:
        return
    LIVE["at"] = time.time()
    import re, subprocess, tempfile
    from collections import Counter
    by, allr = {}, []
    for t in sheet:
        r = floor_row(t)
        if not r[0]:
            continue
        row = [r[7], r[6], r[3], r[4], r[5], r[1], r[2]]   # id, time, shares, rate, amount, buyer, seller
        by.setdefault(r[0], []).append(row); allr.append([r[0]] + row)
    ids = Counter(str(x[1])[:8] for x in allr if len(str(x[1])) >= 8 and str(x[1])[:8].isdigit())
    day = now_np().strftime("%Y-%m-%d")
    if ids:
        top = ids.most_common(1)[0][0]; day = "%s-%s-%s" % (top[:4], top[4:6], top[6:8])
    key = lambda x: int(x[0]) if str(x[0]).isdigit() else 0
    d = tempfile.mkdtemp(); os.makedirs(d + "/floor")
    cols = ["id", "time", "qty", "rate", "amount", "buyer", "seller"]
    for sy, rows in by.items():
        rows.sort(key=key)
        json.dump({"d": day, "s": sy, "cols": cols, "rows": rows}, open("%s/floor/%s.json" % (d, re.sub(r"[^A-Z0-9_.-]", "_", sy)), "w"), separators=(",", ":"))
    # one line per stock for the market page (about 25 KB): last price, shares, amount, trades, high, low and first price of the day. Lets the page work without the database or the live connection.
    summ = []
    for sy, rows in by.items():
        ps = [x[3] for x in rows if x[3]]
        if ps:
            summ.append([sy, ps[-1], round(sum(x[2] for x in rows)), round(sum(x[4] for x in rows)), len(rows), max(ps), min(ps), ps[0]])
    # the exchange's own NEPSE index graph of the session so far (one value a minute): the real index now and the line since the open. Thinned to about 150 points.
    idxs, nvals = [], 0
    try:
        vals = []
        for x in nepse.getDailyNepseIndexGraph() or []:
            v = x[1] if isinstance(x, (list, tuple)) and len(x) > 1 else (pick(x, "value", "close", "y") if isinstance(x, dict) else None)
            try:
                v = float(v)
            except Exception:
                continue
            if v > 0:
                vals.append(round(v, 2))
        nvals = len(vals); step = max(1, len(vals) // 150); idxs = vals[::step]
        if vals and idxs[-1] != vals[-1]:
            idxs.append(vals[-1])
    except Exception as e:
        print("index graph not added:", type(e).__name__)
    # the same session graph for every other index (Sensitive, Float, sectors ...): only the latest value of each, so the header chips and the index list can be live too
    ixl = {}
    for code, meth in (("SENSITIVE", "getDailySensitiveIndexGraph"), ("FLOAT", "getDailyFloatIndexGraph"), ("SENFLOAT", "getDailySensitiveFloatIndexGraph"), ("BANKING", "getDailyBankSubindexGraph"), ("DEVBANK", "getDailyDevelopmentBankSubindexGraph"), ("FINANCE", "getDailyFinanceSubindexGraph"), ("HOTELS", "getDailyHotelTourismSubindexGraph"), ("HYDROPOWER", "getDailyHydroSubindexGraph"), ("INVESTMENT", "getDailyInvestmentSubindexGraph"), ("LIFEINSU", "getDailyLifeInsuranceSubindexGraph"), ("MANUFACTURE", "getDailyManufacturingSubindexGraph"), ("MICROFINANCE", "getDailyMicrofinanceSubindexGraph"), ("MUTUAL", "getDailyMutualfundSubindexGraph"), ("NONLIFEINSU", "getDailyNonLifeInsuranceSubindexGraph"), ("OTHERS", "getDailyOthersSubindexGraph"), ("TRADING", "getDailyTradingSubindexGraph")):
        try:
            last = None
            for x in getattr(nepse, meth)() or []:
                v = x[1] if isinstance(x, (list, tuple)) and len(x) > 1 else (pick(x, "value", "close", "y") if isinstance(x, dict) else None)
                try: v = float(v)
                except Exception: continue
                if v > 0: last = round(v, 2)
            if last: ixl[code] = last
        except Exception as e:
            print("index", code, "not added:", type(e).__name__)
    json.dump({"d": day, "at": now_np().strftime("%Y-%m-%d %H:%M:%S"), "n": len(allr), "idx": idxs, "idxn": nvals, "ix": ixl, "cols": ["symbol", "last", "qty", "amount", "trades", "high", "low", "open"], "rows": summ}, open(d + "/floor/_sum.json", "w"), separators=(",", ":"))
    allr.sort(key=lambda x: key(x[1:]), reverse=True)
    json.dump({"d": day, "at": now_np().strftime("%Y-%m-%d %H:%M:%S"), "n": len(allr), "cols": ["symbol"] + cols, "rows": allr[:500]}, open(d + "/floor/_all.json", "w"), separators=(",", ":"))
    git = lambda *a: subprocess.run(("git",) + a, cwd=d, check=True, capture_output=True, timeout=90)
    try:
        git("init", "-q"); git("checkout", "-q", "-b", "live"); git("add", "-A")
        git("-c", "user.name=sanket-bot", "-c", "user.email=sanket-bot@users.noreply.github.com", "commit", "-qm", "live floorsheet " + now_np().strftime("%H:%M"))
        git("push", "-q", "-f", "https://x-access-token:%s@github.com/%s.git" % (tok, repo), "live")
        print("live floorsheet published: %d trades, %d stocks" % (len(allr), len(by)))
    except Exception as e:
        print("live floorsheet not published:", type(e).__name__)
    finally:
        import shutil; shutil.rmtree(d, ignore_errors=True)


def sheet_agg():
    """Today's trades reduced to one line per stock: the price of its newest trade, total quantity, total amount and number of trades."""
    sheet = nepse.getFloorSheet() or []
    try:
        pr, al = tape_build(sheet, TAPE)
        sig = json.dumps([[a["s"], a["n"], a["lean"]] for a in al])
        if pr or sig != TAPE["sig"]:
            TAPE["sig"] = sig
            send("tape", d=now_np().strftime("%Y-%m-%d"), prints=pr, alerts=al)
    except Budget:
        raise
    except Exception as e:
        print("tape skipped:", repr(e))
    try:
        publish_live_floor(sheet)
    except Exception as e:
        print("live floor skipped:", type(e).__name__)
    agg = {}
    for t in sheet:
        s = str(pick(t, "stockSymbol", "symbol", default="")).upper()
        if not s:
            continue
        a = agg.setdefault(s, {"q": 0.0, "a": 0.0, "n": 0, "at": "", "p": 0.0})
        a["q"] += num(pick(t, "contractQuantity"))
        a["a"] += num(pick(t, "contractAmount"))
        a["n"] += 1
        at = str(pick(t, "tradeTime", default=""))
        if at >= a["at"]:
            a["at"], a["p"] = at, num(pick(t, "contractRate"))
    return agg, len(sheet)


def overlay(rows, agg):
    """NEPSE's live-market list is only refreshed once a minute; the trades are newer, so the last trade price wins."""
    for r in rows:
        a = agg.get(r["symbol"])
        if a and a["p"] > 0 and a["q"] >= r["v"]:
            r["c"], r["v"], r["t"], r["trades"] = a["p"], a["q"], a["a"], a["n"]
            r["h"], r["l"] = max(r["h"], a["p"]), min(r["l"] or a["p"], a["p"])
            if r["prev"] > 0:
                r["chg"] = round((a["p"] / r["prev"] - 1) * 100, 2)
    return rows


def cmd_live(until_close=False):
    """Every NP_EVERY seconds (default 3): the last trade price of each stock from today's floorsheet, on top of NEPSE's once-a-minute
    market list. Only stocks that changed are sent, so the free database is not flooded; the whole market is saved again every 15 minutes.
    Set NP_TRADES=0 to use only the once-a-minute list."""
    every = max(1.0, float(os.environ.get("NP_EVERY", "3")))
    use_trades = os.environ.get("NP_TRADES", "1") != "0"
    push_symbols()
    seen, full_at, flow_at, index_at, subs_at, busiest = {}, 0.0, 0.0, 0.0, 0.0, []
    global DEPTH_ON
    if not DEPTH_ON:
        DEPTH_ON = True
        threading.Thread(target=depth_loop, args=(lambda: list(busiest),), daemon=True).start()
    while True:
        if not market_open():
            if until_close:
                print("market closed", now_np().strftime("%H:%M"))
                return
            print("market closed", now_np().strftime("%H:%M"))
            seen.clear()
            time.sleep(60)
            continue
        t0 = time.time()
        try:
            rows = today_rows()
            n_trades = 0
            if use_trades:
                try:
                    agg, n_trades = sheet_agg()
                    rows = overlay(rows, agg)
                except Exception as e:
                    print("floorsheet skipped:", repr(e))
            if time.time() - index_at > 45:  # the NEPSE index moves every minute; the sector indices follow every 5 minutes
                index_at = time.time()
                every5 = time.time() - subs_at > 290
                if every5:
                    subs_at = time.time()
                push_index(now_np().strftime("%Y-%m-%d"), main_only=not every5)
            full = time.time() - full_at > 1800
            out = [r for r in rows if full or seen.get(r["symbol"]) != (r["c"], r["v"])]
            for r in rows:
                seen[r["symbol"]] = (r["c"], r["v"])
            busiest[:] = [r["symbol"] for r in sorted(rows, key=lambda r: -r["t"])[:8]]
            if out or full:
                flow = time.time() - flow_at > 60
                if flow:
                    flow_at = time.time()
                send("live", total=sum(r["t"] for r in rows), persist=full, flow=flow, rows=[{"symbol": r["symbol"], "ltp": r["c"], "chg": r["chg"], "v": r["v"], "t": r["t"], "o": r["o"], "h": r["h"], "l": r["l"], "pv": r["prev"], "n": r["trades"]} for r in out])
                if full:
                    full_at = time.time()
            print(now_np().strftime("%H:%M:%S"), "changed", len(out), "of", len(rows), "| trades", n_trades, "| %.1fs" % (time.time() - t0), "| minute list", last_stamp[0][11:19])
        except Budget:
            print("daily write budget used up: live prices still reach the browsers; saving resumes after 05:45 Nepal time")
            full_at = time.time()
            time.sleep(60)
        except Exception as e:
            print("live failed:", repr(e))
            time.sleep(5)
        time.sleep(max(0.0, every - (time.time() - t0)))


def push_index(day, main_only=False):
    """The NEPSE index and the sector indices as they stand now (while the market is open) or at the close."""
    try:
        idx = []
        for r in (nepse.getNepseIndex() or []) + ([] if main_only else (nepse.getNepseSubIndices() or [])):
            name = str(pick(r, "index", "indexName", default="")).strip()
            if name.upper() in ("NEPSE INDEX", "NEPSE"):
                name = "NEPSE"
            idx.append({"name": name, "d": day, "value": num(pick(r, "currentValue", "close")), "chg": num(pick(r, "perChange", "percentageChange")), "turnover": 0})
        send("index", rows=[x for x in idx if x["name"] and x["value"] > 0])
    except Budget:
        raise
    except Exception as e:
        print("index failed:", e)


def prune_floor(rows, per_stock=8, per_broker=10):
    """Keep only the rows the pages use: for every stock its biggest buyers and sellers, and for every broker its biggest buys and sells (everything else stays in the free repository archive).
    About 12,000 broker-by-stock rows a day become about 5,000 (15,000 writes), saved once a day."""
    keep = set()
    by_s, by_b = {}, {}
    for r in rows:
        by_s.setdefault(r["symbol"], []).append(r)
        by_b.setdefault(r["broker"], []).append(r)
    for grp, n in ((by_s, per_stock), (by_b, per_broker)):
        for lst in grp.values():
            for key in ("buy_a", "sell_a"):
                for r in sorted(lst, key=lambda x: -x[key])[:n]:
                    if r[key] > 0:
                        keep.add((r["broker"], r["symbol"]))
    out = [r for r in rows if (r["broker"], r["symbol"]) in keep]
    print("floor rows kept for the database: %d of %d" % (len(out), len(rows)))
    return out


def cmd_close():
    day = trade_day()
    push_symbols()
    rows = today_rows()
    send("prices", d=day, rows=rows)
    push_index(day)
    stored = 0
    try:  # floorsheet totals per broker and stock (the single trades are not stored)
        agg = {}
        for t in nepse.getFloorSheet() or []:
            s = str(pick(t, "stockSymbol", "symbol", default="")).upper()
            q, a = num(pick(t, "contractQuantity", "quantity")), num(pick(t, "contractAmount", "amount"))
            b, sl = int(num(pick(t, "buyerMemberId", "buyerBroker"))), int(num(pick(t, "sellerMemberId", "sellerBroker")))
            if not s:
                continue
            x = agg.setdefault((b, s), [0, 0, 0, 0]); x[0] += q; x[1] += a
            y = agg.setdefault((sl, s), [0, 0, 0, 0]); y[2] += q; y[3] += a
        out = [{"broker": k[0], "symbol": k[1], "buy_q": v[0], "buy_a": v[1], "sell_q": v[2], "sell_a": v[3]} for k, v in agg.items() if k[0] > 0]
        out = prune_floor(out)
        if not out:
            print("broker numbers are hidden by NEPSE until the market has closed; run close again after 15:00")
        for i in range(0, len(out), 400):
            send("floor", d=day, first=(i == 0), last=(i + 400 >= len(out)), force=bool(os.environ.get("NP_FORCE")), rows=out[i:i + 400])
        stored = len(out)
        print("floorsheet rows:", len(out))
    except Budget:
        raise
    except Exception as e:
        print("floorsheet failed:", e)
    print(send("close", d=day))
    return stored


def history_rows(symbol, start, end):
    d = nepse.getCompanyPriceVolumeHistory(symbol, start, end) or {}
    if isinstance(d, dict):
        pages = int(num(d.get("totalPages")) or 1)
        if pages > 1:
            print("  ! %s %s..%s has %d pages; only the first was read" % (symbol, start, end, pages))
        return d.get("content") or []
    return d


def cmd_history():
    """One-time: about six years of daily prices for every listed company. Takes an hour or more; it can be stopped and run again."""
    today = now_np().date()
    years = int(os.environ.get("NP_YEARS", "6"))
    chunks = []  # NEPSE returns about one year per request, so ask one year at a time
    for k in range(years, 0, -1):
        chunks.append(((today - dt.timedelta(days=365 * k)).strftime("%Y-%m-%d"), (today - dt.timedelta(days=365 * (k - 1) + (1 if k > 1 else 0))).strftime("%Y-%m-%d")))
    push_symbols()
    first = True
    have = {}
    try:
        have = requests.get(API + "/api/np/have", timeout=30).json().get("bars", {})
    except Exception as e:
        print("could not read what is already stored:", e)
    sec = sectors()
    try:  # busiest stocks first, so the analysis and picks work after the first day; funds, debentures and preference shares last
        turn = {r["symbol"]: r["t"] for r in today_rows()}
    except Exception:
        turn = {}
    def rank(sym):
        sector = str(sec[sym][1]).lower()
        late = any(w in sector for w in ("debenture", "mutual", "preference", "promoter", "fund"))
        return (late, -turn.get(sym, 0), sym)
    for s in sorted(sec, key=rank):
        if have.get(s, 0) >= 200 and not os.environ.get("NP_FORCE"):
            continue  # already stored; the free database allows only about 100,000 row writes a day
        if AUTO and market_open():
            return "paused"  # tomorrow's session is starting; history continues after the close
        if "/" in s:
            continue  # debenture series with a slash in the code cannot be addressed
        try:
            data = []
            for a, b in chunks:
                got = history_rows(s, a, b)
                if first:
                    print("  window %s..%s -> %d rows" % (a, b, len(got)))
                data += got
                time.sleep(0.2)
            first = False
            seen, bars = set(), []
            for r in sorted(data, key=lambda r: str(pick(r, "businessDate", default=""))):
                d = str(pick(r, "businessDate", default=""))[:10]
                c = num(pick(r, "closePrice", "lastTradedPrice"))
                if not d or d in seen or c <= 0:
                    continue
                seen.add(d)
                prev = bars[-1]["c"] if bars else 0
                nepse_prev = num(pick(r, "previousDayClosePrice", "previousClose", "previousDayClose"))  # NEPSE's own (bonus/right adjusted) previous close, when the row has it
                bars.append({"d": d, "o": prev or c, "h": num(pick(r, "highPrice")) or c, "l": num(pick(r, "lowPrice")) or c, "c": c, "prev": nepse_prev or prev,
                             "v": num(pick(r, "totalTradedQuantity")), "t": num(pick(r, "totalTradedValue")), "trades": num(pick(r, "totalTrades"))})
            for i in range(0, len(bars), 800):
                send("history", symbol=s, bars=bars[i:i + 800])
            print(s, len(bars))
        except Budget:
            print("Today's write budget is used up. Nothing is lost: it continues with the stocks not yet stored after 05:45 Nepal time.")
            return "budget"
        except Exception as e:
            print(s, "failed:", repr(e))
        time.sleep(0.5)
    return "done"


LONG_URL = "https://raw.githubusercontent.com/Aabishkar2/nepse-data/main/data/company-wise/%s.csv"


def parse_company_page(html):
    """Company figures from a public company page: earnings per share (with the quarter), P/E, book value, P/B, market value, 52-week range, latest dividend and bonus."""
    import re, html as H
    h = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    txt = H.unescape(re.sub(r"(?s)<[^>]+>", " ", h)).replace("\xa0", " ")
    txt = re.sub(r"\s+", " ", txt)
    N = r"(-?[\d,]+(?:\.\d+)?)"
    def f(m, i=1):
        return float(m.group(i).replace(",", "")) if m else None
    out = {}
    m = re.search(r"\bEPS\s*" + N + r"\s*\(\s*FY\s*:\s*([\d\-/]+)\s*,?\s*Q\s*:\s*(\d)\s*\)", txt)
    if m: out["eps"], out["fy"], out["q"] = f(m), m.group(2), int(m.group(3))
    else:
        m = re.search(r"\bEPS\s*" + N, txt)
        if m: out["eps"] = f(m)
    for key, pat in (("pe", r"P/E Ratio\s*"), ("bv", r"Book Value\s*"), ("pbv", r"\bPBV\s*"), ("mcap", r"Market Capitalization\s*"), ("shares", r"Shares Outstanding\s*")):
        m = re.search(pat + N, txt)
        if m: out[key] = f(m)
    m = re.search(r"52 Weeks High - Low\s*" + N + r"\s*-\s*" + N, txt)
    if m: out["hi52"], out["lo52"] = f(m, 1), f(m, 2)
    m = re.search(r"% Dividend\s*" + N + r"\s*\(\s*FY\s*:\s*([\d\-/]+)\s*\)", txt)
    if m: out["div_pct"], out["div_fy"] = f(m), m.group(2)
    m = re.search(r"% Bonus\s*" + N + r"\s*\(\s*FY\s*:\s*([\d\-/]+)\s*\)", txt)
    if m: out["bonus_pct"], out["bonus_fy"] = f(m), m.group(2)
    return out


def cmd_fundamentals():
    """EPS, P/E, book value, P/B, dividend and bonus for every listed company, read politely (one page about every second) from the public
    company pages on merolagani.com. Run it daily; `python feed.py fundamentals NABIL NICA` only prints what it reads, for a check."""
    only = [a.upper() for a in sys.argv[2:]]
    sec = sectors()
    symbols = only or sorted(s for s in sec if "/" not in s and not any(w in str(sec[s][1]).lower() for w in ("debenture", "preference", "promoter")))
    batch, got, miss = [], 0, []
    for i, s in enumerate(symbols):
        try:
            r = requests.get("https://merolagani.com/CompanyDetail.aspx?symbol=" + s, headers={"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}, timeout=25)
            d = parse_company_page(r.text) if r.status_code == 200 else {}
        except Exception as e:
            d = {}
            print("  ! %s: %r" % (s, e))
        if d.get("eps") is not None or d.get("bv") is not None:
            d["symbol"] = s; batch.append(d); got += 1
            if only or got <= 3:
                print("  %s -> %s" % (s, {k: v for k, v in d.items() if k != "symbol"}))
        else:
            miss.append(s)
        if len(batch) >= 40 and not only:
            send("fund", rows=batch); batch = []
        time.sleep(1.0)
    if batch and not only:
        send("fund", rows=batch)
    print("fundamentals: %d read, %d without figures%s" % (got, len(miss), (" (e.g. " + ", ".join(miss[:8]) + ")") if miss else ""))


def parse_events_page(html):
    """Event headlines from one day of the public events calendar: the linked headlines first; if the page has no such links, the lines that sit in front of a date."""
    import re, html as H
    out, seen = [], set()
    for m in re.finditer(r"(?is)<a\b[^>]*href=[\"']([^\"']*eventdetail/[^\"']+)[\"'][^>]*>(.*?)</a>", html):
        t = re.sub(r"\s+", " ", H.unescape(re.sub(r"(?s)<[^>]+>", " ", m.group(2)))).strip()
        if len(t) >= 6 and t not in seen:
            seen.add(t); u = m.group(1); out.append({"title": t, "url": ("https://www.sharesansar.com" + u) if u.startswith("/") else u})
    if out:
        return out
    h = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    txt = re.sub(r"\s+", " ", H.unescape(re.sub(r"(?s)<[^>]+>", " ", h)))
    i = txt.find("Financial Events")
    txt = txt[i + len("Financial Events"):] if i >= 0 else txt
    for m in re.finditer(r"([A-Z0-9][^|]{8,220}?)\s+(?:Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday), [A-Z][a-z]+ \d{1,2}, \d{4}", txt):
        t = m.group(1).strip()
        if t not in seen and not t.lower().startswith(("home", "login")):
            seen.add(t); out.append({"title": t, "url": ""})
    return out


def cmd_events():
    """Calendar of AGM days, book-close dates, right shares, IPOs, auctions and listings, one page per day from the public events calendar.
    `python feed.py events` reads from 7 days ago to 75 days ahead (daily run); `events 400` reads 400 days back too (one-off, to fill in the past);
    add `dry` to only print what is read and store nothing."""
    args = [a for a in sys.argv[2:]]
    dry = "dry" in args
    nums = [int(a) for a in args if a.isdigit()]
    back = nums[0] if nums else 7
    ahead = nums[1] if len(nums) > 1 else 75
    today = now_np().date()
    batch, pages, total, empty = [], 0, 0, 0
    for off in range(-back, ahead + 1):
        d = (today + dt.timedelta(days=off)).isoformat()
        try:
            r = requests.get("https://www.sharesansar.com/events/" + d, headers={"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}, timeout=25)
            ev = parse_events_page(r.text) if r.status_code == 200 else []
            if r.status_code != 200:
                print("  ! %s HTTP %s" % (d, r.status_code))
        except Exception as e:
            ev = []
            print("  ! %s: %r" % (d, e))
        pages += 1
        if not ev:
            empty += 1
        for e in ev:
            batch.append({"d": d, "title": e["title"], "url": e.get("url", "")}); total += 1
        if (dry and pages <= 3) or (not dry and pages == 1):
            print("  %s -> %d events%s" % (d, len(ev), "; e.g. " + " | ".join(x["title"][:70] for x in ev[:3]) if ev else ""))
        if len(batch) >= 150 and not dry:
            try:
                send("events", rows=batch)
            except Budget:
                print("  database budget used: the rest of the calendar is kept in the repository only")
            batch = []
        time.sleep(0.6)
    if batch and not dry:
        try:
            send("events", rows=batch)
        except Budget:
            print("  database budget used: kept in the repository only")
    print("events: %d days read, %d events%s, %d days without events" % (pages, total, " (dry run, nothing stored)" if dry else " stored", empty))


FLOOR_KEEP = 120


def floor_index():
    """Rewrites data/floor/index.json from the day files present (newest FLOOR_KEEP kept) and returns the list of days."""
    days = sorted(x[:-8] for x in os.listdir("data/floor") if x.endswith(".json.gz") and len(x) == 18)
    for old in days[:-FLOOR_KEEP]:
        os.remove("data/floor/%s.json.gz" % old)
    days = days[-FLOOR_KEEP:]
    json.dump({"days": days, "updated": dt.datetime.utcnow().isoformat() + "Z"}, open("data/floor/index.json", "w"))
    return days


def hhmmss(v):
    t = str(v or "")
    t = t.split("T")[-1] if "T" in t else t.split(" ")[-1]
    return t[:8]


def floor_row(t, fallback=""):
    s = str(pick(t, "stockSymbol", "symbol", default=fallback) or fallback).upper()
    return [s, int(num(pick(t, "buyerMemberId", "buyerBroker"))), int(num(pick(t, "sellerMemberId", "sellerBroker"))), num(pick(t, "contractQuantity", "quantity")),
            num(pick(t, "contractRate", "rate")), num(pick(t, "contractAmount", "amount")), hhmmss(pick(t, "tradeTime", "contractTime", "businessDate", default="")), str(pick(t, "contractId", "id", default=""))]


OPEN_FLOOR = "https://raw.githubusercontent.com/rajeevpaudel/nepse-history/main/data/floorsheet/%s/%s.csv"
OPEN_HIST = "https://raw.githubusercontent.com/menaceXnadin/nepse-historical-market-data-csv/master/data/"


def cmd_floorback():
    """Fills in past days of the floorsheet archive from the open NEPSE floorsheet dataset (NEPSE itself only serves the current day).
    `python feed.py floorback 60` saves the 60 most recent missing trading days, newest first; days already saved are skipped. Run again to go further back."""
    import csv, gzip, io
    want = int((sys.argv[2:] or ["30"])[0])
    os.makedirs("data/floor", exist_ok=True)
    have = set(x[:-8] for x in os.listdir("data/floor") if x.endswith(".json.gz"))
    today = now_np().date()
    done = missing = 0
    for back in range(1, 800):
        d = today - dt.timedelta(days=back)
        ds = d.isoformat()
        if d.weekday() in (5,) or ds in have:
            continue
        if done >= want or missing >= 25:
            break
        try:
            r = requests.get(OPEN_FLOOR % (ds[:4], ds), timeout=90)
        except Exception as e:
            print("%s: %r" % (ds, e))
            missing += 1
            continue
        if r.status_code == 404:
            print("%s: not in the dataset (holiday or not added yet)" % ds)
            missing += 1
            continue
        if r.status_code != 200:
            print("%s: HTTP %s" % (ds, r.status_code))
            missing += 1
            continue
        missing = 0
        rows = []
        for t in csv.DictReader(io.StringIO(r.text)):
            try:
                rows.append([str(t["symbol"]).upper(), int(float(t["buyer"] or 0)), int(float(t["seller"] or 0)), float(t["quantity"]), float(t["rate"]), float(t["amount"]), "", str(t["transaction_no"])])
            except Exception:
                continue
        if len(rows) < 500:
            print("%s: only %d trades, skipped" % (ds, len(rows)))
            continue
        body = json.dumps({"d": ds, "cols": ["symbol", "buyer", "seller", "qty", "rate", "amount", "time", "id"], "rows": rows}, separators=(",", ":"))
        with gzip.open("data/floor/%s.json.gz" % ds, "wt", encoding="utf-8", compresslevel=9) as f:
            f.write(body)
        have.add(ds)
        done += 1
        print("%s: %d trades saved (%d of %d)" % (ds, len(rows), done, want))
    kept = floor_index()
    print("floorback finished: %d days added, %d days in the archive" % (done, len(kept)))


def cmd_openhist():
    """One-off import of history from open datasets: every company's reported quarters (profit, EPS, net worth, ROE) since FY 073/074 and the sector index
    history (last 400 days). `python feed.py openhist` imports both; `openhist quarters` or `openhist index` imports one."""
    import csv, io
    only = sys.argv[2] if len(sys.argv) > 2 else ""
    if only in ("", "quarters"):
        r = requests.get(OPEN_HIST + "quarterly_reports.csv", timeout=90)
        r.raise_for_status()
        rows = []
        for t in csv.DictReader(io.StringIO(r.text)):
            q = str(t.get("quarter", "")).lower().replace("q", "")
            if not t.get("symbol") or not q.isdigit():
                continue
            rows.append({"symbol": t["symbol"], "fy": t["fiscal_year"], "q": int(q), "eps": t.get("eps", ""), "net_profit": t.get("net_profit", ""), "net_worth": t.get("net_worth", ""), "roe": t.get("roe", ""),
                         "roa": t.get("roa", ""), "paidup": t.get("paidup_capital", ""), "assets": t.get("total_assets", ""), "deposit": t.get("deposit", "")})
        print("quarterly reports: %d rows read" % len(rows))
        for i in range(0, len(rows), 250):
            send("quarters", rows=rows[i:i + 250])
        print("quarterly reports stored")
    if only in ("", "index"):
        codes = ["NEPSE", "BANKING", "DEVBANK", "FINANCE", "HOTELS", "HYDROPOWER", "INVESTMENT", "LIFEINSU", "NONLIFEINSU", "MANUFACTURE", "MICROFINANCE", "MUTUAL", "OTHERS", "TRADING"]
        cutoff = (now_np().date() - dt.timedelta(days=400)).isoformat()
        for code in codes:
            folder = "index" if code == "NEPSE" else "subindices"
            r = requests.get("%s%s/adjusted/%s_adjusted.csv" % (OPEN_HIST, folder, code), timeout=60)
            if r.status_code != 200:
                print("  %s: HTTP %s" % (code, r.status_code))
                continue
            rows = []
            prev = None
            for t in csv.DictReader(io.StringIO(r.text)):
                d = str(t["time"])[:10]
                v = float(t["close"] or 0)
                if d >= cutoff and v > 0:
                    rows.append({"code": code, "d": d, "value": v, "chg": round((v / prev - 1) * 100, 2) if prev else 0, "turnover": float(t.get("volume") or 0) if code == "NEPSE" else 0})
                prev = v if v > 0 else prev
            for i in range(0, len(rows), 250):
                send("indexhist", rows=rows[i:i + 250])
            print("  %s: %d days sent" % (code, len(rows)))
    print("open history import finished")


def parse_mfnav(html):
    """Rows of the monthly mutual fund NAV table: [{symbol, name, label, nav, prev}]. The table header reads 'NAV as of <month>' then 'NAV as of <previous month>'."""
    import re, html as H
    out, label = [], ""
    m = re.search(r"NAV as of\s+([A-Za-z]+)", H.unescape(re.sub(r"(?s)<[^>]+>", " ", html)))
    if m:
        label = m.group(1)
    for tr in re.findall(r"(?is)<tr\b.*?</tr>", html):
        cells = [re.sub(r"\s+", " ", H.unescape(re.sub(r"(?s)<[^>]+>", " ", c))).strip() for c in re.findall(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>", tr)]
        if len(cells) < 5:
            continue
        for i, c in enumerate(cells):
            if re.fullmatch(r"[A-Z0-9]{3,10}", c) and re.search(r"[A-Z]", c) and i + 2 < len(cells):
                try:
                    nav, prev = float(cells[i + 1].replace(",", "")), float(cells[i + 2].replace(",", ""))
                except ValueError:
                    break
                if nav > 0:
                    out.append({"symbol": c, "name": cells[i - 1] if i else "", "label": label, "nav": nav, "prev": prev})
                break
    return out


MFNAV_SEED = """
mangsir 2024-01-02; shrawan 2023-09-04; shrawan 2024-09-05; kartik 2024-12-02; mangsir 2025-01-01; poush 2025-01-30
kartik 2025-12-02; mangsir 2025-12-31; poush 2026-02-02; magh 2026-03-01; falgun 2026-03-31; chaitra 2026-05-03
baisakh 2026-06-01; jestha 2026-06-30; ashad 2026-08-03; shrawan 2026-09-02; ashwin 2026-11-03
""".replace("\n", ";")
MFNAV_SEED_URLS = {
    ("mangsir", "2025-01-01"): "mangsir-insights-mutual-fund-trends-in-nepal-sector-allocations-top-stocks-and-nav-movements-unveiled-2025-01-01",
    ("poush", "2025-01-30"): "overview-of-mutual-fund-trends-in-nepal-sector-wise-investments-top-stocks-and-nav-changes-in-poush-2025-01-30",
    ("ashad", "2026-08-03"): "how-did-the-mutual-funds-perform-in-ashad-a-complete-analysis-of-multiple-factors-2026-08-03",
}


def mfnav_seed_links():
    out = []
    for part in MFNAV_SEED.split(";"):
        part = part.strip()
        if not part:
            continue
        mon, day = part.split()
        slug = MFNAV_SEED_URLS.get((mon, day)) or "know-how-did-the-mutual-funds-perform-in-%s-a-complete-analysis-of-multiple-factors-%s" % (mon, day)
        out.append("https://www.sharesansar.com/newsdetail/" + slug)
    return out


def cmd_mfnav():
    """Monthly NAV per unit of every mutual fund, from the public monthly mutual fund analysis articles.
    `python feed.py mfnav` reads the newest 2 articles; `mfnav 12` the newest 12; `mfnav all` also reads every known monthly article back to 2023 (one-off); add `dry` to print only."""
    import re
    args = sys.argv[2:]
    dry = "dry" in args
    nums = [int(a) for a in args if a.isdigit()]
    want = 999 if "all" in args else (nums[0] if nums else 2)
    H = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}
    links, seen = [], set()
    if "all" in args:
        links = mfnav_seed_links(); seen = set(links)
    for page in ("https://www.sharesansar.com/category/mutual-fund", "https://www.sharesansar.com/category/mutual-fund?page=2", "https://www.sharesansar.com/category/mutual-fund?page=3", "https://www.sharesansar.com/category/mutual-fund?page=4", "https://www.sharesansar.com/category/mutual-fund?page=5", "https://www.sharesansar.com/category/mutual-fund?page=6"):
        try:
            r = requests.get(page, headers=H, timeout=30)
        except Exception as e:
            print("list page failed:", repr(e))
            continue
        print(page, "->", r.status_code, len(r.text))
        for u in re.findall(r"""href=["']([^"']*newsdetail/[^"']+)["']""", r.text):
            if u not in seen and re.search(r"(perform|nav-changes|monthly-analysis|mutual-fund-trends|mutual-funds?-in|insights)", u) and re.search(r"\d{4}-\d{2}-\d{2}", u):
                seen.add(u); links.append(u if u.startswith("http") else "https://www.sharesansar.com" + u)
        if len(links) >= want * 2:
            break
    print("%d article links to try" % len(links))
    got = 0
    used = set()
    for u in sorted(links, key=lambda x: re.findall(r"\d{4}-\d{2}-\d{2}", x)[-1], reverse=True):
        if got >= want:
            break
        day = re.findall(r"\d{4}-\d{2}-\d{2}", u)[-1]
        try:
            r = requests.get(u, headers=H, timeout=40)
            rows = parse_mfnav(r.text)
        except Exception as e:
            print(day, "failed:", repr(e))
            continue
        if len(rows) < 10:
            print(day, "no NAV table found (%d rows) %s" % (len(rows), u))
            continue
        label = rows[0]["label"]
        if day in used:
            continue
        used.add(day)
        print("%s: %s, %d funds (%s)" % (day, label, len(rows), u))
        if not dry:
            for i in range(0, len(rows), 100):
                send("mfnav", rows=[dict(x, d=day) for x in rows[i:i + 100]])
        got += 1
    print("mfnav: %d months read" % got)


def flow_day(text):
    """One day of the open floorsheet (CSV text) boiled down per stock: trades, shares, turnover, high and low rate, and the 5 brokers who bought and sold most.
    Returns {symbol: [trades, qty, amount, hi, lo, [[broker, qty, avg_rate]...buyers], [[broker, qty, avg_rate]...sellers]]}."""
    import csv, io
    agg = {}
    for t in csv.DictReader(io.StringIO(text)):
        try:
            sy = str(t["symbol"]).upper(); q = float(t["quantity"]); r = float(t["rate"]); b = int(float(t["buyer"] or 0)); sl = int(float(t["seller"] or 0))
        except Exception:
            continue
        a = agg.setdefault(sy, [0, 0.0, 0.0, 0.0, 1e18, {}, {}])
        a[0] += 1; a[1] += q; a[2] += q * r; a[3] = max(a[3], r); a[4] = min(a[4], r)
        x = a[5].setdefault(b, [0.0, 0.0]); x[0] += q; x[1] += q * r
        y = a[6].setdefault(sl, [0.0, 0.0]); y[0] += q; y[1] += q * r
    out = {}
    for sy, a in agg.items():
        top = lambda m: [[k, int(v[0]), round(v[1] / v[0], 2)] for k, v in sorted(m.items(), key=lambda kv: -kv[1][0])[:5]]
        out[sy] = [a[0], int(a[1]), round(a[2]), a[3], a[4] if a[4] < 1e17 else 0, top(a[5]), top(a[6])]
    return out


def cmd_flowhist():
    """Whole history of who bought and sold each stock, from the open floorsheet dataset (2015 onwards), kept small: one file per stock and year in data/flow/<year>/
    with one line per trading day (trades, shares, turnover, high, low and the top 5 buying and selling brokers), in one folder per year.
    `python feed.py flowhist 2025` does one year; `flowhist 2023 2026` does 2023 to 2026. Days already saved are skipped, so it can be run again."""
    import gzip, re
    from concurrent.futures import ThreadPoolExecutor
    a = [int(x) for x in sys.argv[2:] if x.isdigit()]
    y0, y1 = (a[0], a[1] if len(a) > 1 else a[0]) if a else (now_np().year, now_np().year)
    cols = ["d", "trades", "qty", "amount", "hi", "lo", "buyers", "sellers"]
    # One folder per year (data/flow/<year>/<SYMBOL>.json.gz), so runs for different years never touch the same files.
    fname = lambda sy, yr: "data/flow/%d/%s.json.gz" % (yr, re.sub(r"[^A-Z0-9_.-]", "_", sy))
    def load(sy, yr):
        f = fname(sy, yr)
        if os.path.exists(f):
            try:
                return {r[0]: r for r in json.load(gzip.open(f, "rt", encoding="utf-8"))["rows"]}
            except Exception:
                pass
        return {}
    today = now_np().date()
    for year in range(y0, y1 + 1):
        os.makedirs("data/flow/%d" % year, exist_ok=True)
        done_f = "data/flow/%d/_days.json" % year
        done = set(json.load(open(done_f))) if os.path.exists(done_f) else set()
        days = []
        d = dt.date(year, 1, 1)
        while d.year == year and d <= today:
            if d.weekday() not in (5,) and d.isoformat() not in done:
                days.append(d.isoformat())
            d += dt.timedelta(days=1)
        print("%d: %d days to read" % (year, len(days)))
        fresh = {}
        def get(ds):
            for _ in range(3):
                try:
                    r = requests.get(OPEN_FLOOR % (ds[:4], ds), timeout=120)
                    if r.status_code == 404:
                        return ds, None
                    if r.status_code == 200:
                        return ds, flow_day(r.text)
                except Exception:
                    time.sleep(2)
            return ds, False
        with ThreadPoolExecutor(max_workers=6) as ex:
            for ds, res in ex.map(get, days):
                if res is False:
                    print("  %s: could not read, will retry next run" % ds)
                    continue
                done.add(ds)
                if res:
                    for sy, v in res.items():
                        fresh.setdefault(sy, {})[ds] = [ds] + v
        for sy, rows in fresh.items():
            cur = load(sy, year); cur.update(rows)
            with gzip.open(fname(sy, year), "wt", encoding="utf-8", compresslevel=9) as f:
                json.dump({"s": sy, "y": year, "cols": cols, "rows": [cur[k] for k in sorted(cur)]}, f, separators=(",", ":"))
        json.dump(sorted(done), open(done_f, "w"))
        print("%d finished: %d days read, %d stocks updated" % (year, len(days), len(fresh)))
    total = sum(len([x for x in os.listdir("data/flow/" + yd) if x.endswith(".gz")]) for yd in os.listdir("data/flow") if os.path.isdir("data/flow/" + yd))
    print("flowhist finished; %d stock-year files in data/flow" % total)


def cmd_pricehist():
    """All daily prices from the open datasets, kept in this repo as small files: data/prices/<SYMBOL>.json.gz (every stock, from the first day the dataset has,
    1995 for the oldest) and data/index/<CODE>.json.gz (NEPSE, float, sensitive and every sector index, from 1997).
    `python feed.py pricehist <folder of nepse-data> <folder of nepse-historical-market-data-csv>`; the workflow downloads both folders first."""
    import csv, gzip, re
    a = [x for x in sys.argv[2:] if not x.isdigit()]
    aab, men = (a + ["", ""])[:2]
    os.makedirs("data/prices", exist_ok=True); os.makedirs("data/index", exist_ok=True)
    safe = lambda sy: re.sub(r"[^A-Z0-9_.-]", "_", sy)
    num = lambda v: (None if str(v).strip().lower() in ("", "nan", "none") else float(v))
    n = rows_total = 0
    for f in sorted(os.listdir(os.path.join(aab, "data/company-wise"))) if aab else []:
        if not f.endswith(".csv"):
            continue
        sy = f[:-4].upper(); out = []; prev = None
        for t in csv.DictReader(open(os.path.join(aab, "data/company-wise", f), encoding="utf-8")):
            try:
                d = t["published_date"][:10]; o, h, l, c = (num(t[k]) for k in ("open", "high", "low", "close"))
            except Exception:
                continue
            if not d or c is None:
                continue
            chg = num(t.get("per_change"))
            if chg is None and prev:
                chg = round((c / prev - 1) * 100, 2)
            out.append([d, o, h, l, c, chg if chg is not None else 0, int(num(t.get("traded_quantity")) or 0), round(num(t.get("traded_amount")) or 0)])
            prev = c
        try:   # rows already saved (repaired or added after the close) win over the open dataset; the dataset only fills days that are missing
            old = {r[0]: r for r in json.load(gzip.open("data/prices/%s.json.gz" % safe(sy), "rt"))["rows"]}
            have = {r[0]: r for r in out}; have.update(old); out = list(have.values())
        except Exception:
            pass
        out.sort(key=lambda r: r[0])
        out = [[(0 if isinstance(x, float) and (x != x or x in (float("inf"), float("-inf"))) else x) for x in r] for r in out]   # Infinity / NaN are not valid JSON and made the browser reject the whole file
        if out:
            with gzip.open("data/prices/%s.json.gz" % safe(sy), "wt", encoding="utf-8", compresslevel=9) as g:
                json.dump({"s": sy, "cols": ["d", "o", "h", "l", "c", "chg", "qty", "amt"], "rows": out}, g, separators=(",", ":"))
            n += 1; rows_total += len(out)
    print("prices: %d stocks, %d rows, first day %s" % (n, rows_total, min([json.load(gzip.open("data/prices/" + x, "rt"))["rows"][0][0] for x in os.listdir("data/prices")] or [""])))
    k = 0
    for folder in ("index", "subindices") if men else ():
        d0 = os.path.join(men, "data", folder, "adjusted")
        for f in sorted(os.listdir(d0)) if os.path.isdir(d0) else []:
            if not f.endswith("_adjusted.csv"):
                continue
            code = f[:-13].upper(); out = []
            for t in csv.DictReader(open(os.path.join(d0, f), encoding="utf-8")):
                try:
                    out.append([t["time"][:10], num(t["open"]), num(t["high"]), num(t["low"]), num(t["close"]), int(num(t.get("volume")) or 0)])
                except Exception:
                    continue
            try:
                have = {r[0]: r for r in out}; have.update({r[0]: r for r in json.load(gzip.open("data/index/%s.json.gz" % safe(code), "rt"))["rows"]}); out = list(have.values())
            except Exception:
                pass
            out.sort(key=lambda r: r[0])
            if out:
                with gzip.open("data/index/%s.json.gz" % safe(code), "wt", encoding="utf-8", compresslevel=9) as g:
                    json.dump({"s": code, "cols": ["d", "o", "h", "l", "c", "vol"], "rows": out}, g, separators=(",", ":"))
                k += 1
                print("  index %s: %d days from %s" % (code, len(out), out[0][0]))
    print("price history finished: %d stocks, %d indices" % (n, k))


INDEX_GRAPHS = [  # code, the client's graph method, the sector (None = the whole market)
    ("NEPSE", "getDailyNepseIndexGraph", None), ("SENSITIVE", "getDailySensitiveIndexGraph", None), ("FLOAT", "getDailyFloatIndexGraph", None),
    ("SENFLOAT", "getDailySensitiveFloatIndexGraph", None), ("BANKING", "getDailyBankSubindexGraph", "Commercial Banks"),
    ("DEVBANK", "getDailyDevelopmentBankSubindexGraph", "Development Banks"), ("FINANCE", "getDailyFinanceSubindexGraph", "Finance"),
    ("HOTELS", "getDailyHotelTourismSubindexGraph", "Hotels And Tourism"), ("HYDROPOWER", "getDailyHydroSubindexGraph", "Hydro Power"),
    ("INVESTMENT", "getDailyInvestmentSubindexGraph", "Investment"), ("LIFEINSU", "getDailyLifeInsuranceSubindexGraph", "Life Insurance"),
    ("MANUFACTURE", "getDailyManufacturingSubindexGraph", "Manufacturing And Processing"), ("MICROFINANCE", "getDailyMicrofinanceSubindexGraph", "Microfinance"),
    ("MUTUAL", "getDailyMutualfundSubindexGraph", "Mutual Fund"), ("NONLIFEINSU", "getDailyNonLifeInsuranceSubindexGraph", "Non Life Insurance"),
    ("OTHERS", "getDailyOthersSubindexGraph", "Others"), ("TRADING", "getDailyTradingSubindexGraph", "Tradings"),
]


def index_day(day):
    """Open, high, low and close of the NEPSE index and of every other index (Sensitive, Float, Sensitive Float and the 13 sector indices) for a finished day, from the exchange's own graph of the day,
    added to data/index/<CODE>.json.gz. Only the last session can be read, so it is done on the day itself."""
    import gzip
    # The exchange's graph is always the LAST SESSION, whatever day we ask for. So it is only this day's graph from 15:05 on the day itself until 10:30 the next morning;
    # at any other time it belongs to another session (a mid-session run once saved half of 2 Dec as 1 Dec), and the day is left empty rather than filled with the wrong numbers.
    now = now_np()
    nm = now.hour * 60 + now.minute
    same = now.date() == day and nm >= 15 * 60 + 5
    nxt = now.date() == day + dt.timedelta(days=1) and nm < 10 * 60 + 30
    if not (same or nxt):
        print("index %s: the graph is not this day's session now, so it is not saved" % day); return
    rows, sec = [], {}
    try:
        rows = json.load(gzip.open("data/day/%s.json.gz" % day.isoformat()[:7], "rt"))["rows"]
        sec = {k: (v or {}).get("s") for k, v in json.load(open("data/off/volume.json"))["rows"].items()}
    except Exception:
        pass
    today = [r for r in rows if r[0] == day.isoformat()]
    total = sum(r[8] for r in today)
    for code, method, sector in INDEX_GRAPHS:
        p = "data/index/%s.json.gz" % code
        try:
            doc = json.load(gzip.open(p, "rt"))
            if any(r[0] >= day.isoformat() for r in doc["rows"]):
                continue
            g = getattr(nepse, method)()
            vals = []
            for x in g or []:
                v = x[1] if isinstance(x, (list, tuple)) and len(x) > 1 else (pick(x, "value", "close", "y") if isinstance(x, dict) else None)
                try:
                    v = float(v)
                except Exception:
                    continue
                if v > 0:
                    vals.append(v)
            if len(vals) < 20:
                print("index %s graph has %d points: not saved" % (code, len(vals))); continue
            amt = total if sector is None else sum(r[8] for r in today if sec.get(r[1]) == sector)
            doc["rows"].append([day.isoformat(), round(vals[0], 2), round(max(vals), 2), round(min(vals), 2), round(vals[-1], 2), amt])
            with gzip.open(p, "wt", encoding="utf-8", compresslevel=9) as f:
                json.dump(doc, f, separators=(",", ":"))
            print("index %s %s: open %.2f high %.2f low %.2f close %.2f" % (code, day, vals[0], max(vals), min(vals), vals[-1]))
        except Exception as e:
            print("index %s skipped: %r" % (code, e))


INDEX_IDS = {"NEPSE": 58, "SENSITIVE": 57, "FLOAT": 62, "SENFLOAT": 63, "BANKING": 51, "DEVBANK": 55, "FINANCE": 60, "HOTELS": 52, "HYDROPOWER": 54, "INVESTMENT": 67,
             "LIFEINSU": 65, "MANUFACTURE": 56, "MICROFINANCE": 64, "MUTUAL": 66, "NONLIFEINSU": 59, "OTHERS": 53, "TRADING": 61}


def index_fill(back_days=12):
    """The exchange's own daily history of every index (open, high, low, close, turnover by date, /api/nots/index/history/<id>) added to data/index/<CODE>.json.gz.
    It fills any missing day and corrects a day whose numbers differ (the exchange's figure is the real one). A day still being traded (the close is 0 until the market closes) is skipped.
    `python feed.py indexfill [days back]`; a large number (4000) rebuilds the whole history."""
    import gzip
    now = now_np(); today = now.date().isoformat(); closed = now.hour * 60 + now.minute >= 15 * 60 + 5
    cutoff = (now.date() - dt.timedelta(days=back_days)).isoformat()
    tot_add = tot_fix = 0
    for code, iid in INDEX_IDS.items():
        p = "data/index/%s.json.gz" % code
        try:
            doc = json.load(gzip.open(p, "rt"))
        except Exception:
            doc = {"cols": ["d", "open", "high", "low", "close", "turnover"], "rows": []}
        have = {r[0]: r for r in doc["rows"]}
        new, page = {}, 0
        try:
            while True:
                d = nepse.requestGETAPI(url="/api/nots/index/history/%d?page=%d&size=100" % (iid, page))
                content = (d or {}).get("content") or []
                if not content:
                    break
                for x in content:
                    dd = str(x.get("businessDate") or ""); close = num(x.get("closingIndex"))
                    if not dd or close <= 0 or (dd == today and not closed):
                        continue
                    new[dd] = [dd, round(num(x.get("openIndex")), 2), round(num(x.get("highIndex")), 2), round(num(x.get("lowIndex")), 2), round(close, 2), round(num(x.get("turnoverValue")))]
                oldest = min(str(x.get("businessDate") or "9999") for x in content)
                page += 1
                if oldest < cutoff or page >= int((d or {}).get("totalPages") or 1):
                    break
                time.sleep(0.4)
        except Exception as e:
            print("index %s history failed: %r" % (code, e)); continue
        added = [k for k in new if k not in have]
        fixed = [k for k in new if k in have and any(abs(float(a or 0) - float(b or 0)) > 0.05 for a, b in zip(have[k][1:5], new[k][1:5]))]
        if not (added or fixed):
            print("index %-12s up to date (%d days checked)" % (code, len(new))); continue
        for k, r in new.items():
            have[k] = r
        doc["rows"] = [have[k] for k in sorted(have)]
        with gzip.open(p, "wt", encoding="utf-8", compresslevel=9) as f:
            json.dump(doc, f, separators=(",", ":"))
        tot_add += len(added); tot_fix += len(fixed)
        print("index %-12s added %d %s, corrected %d %s" % (code, len(added), added[:6], len(fixed), fixed[:6]))
    print("index history: %d days added, %d corrected" % (tot_add, tot_fix))


def cmd_indexday():
    """`python feed.py indexday [days back]`: saves the indices from the exchange's own history (every missing day, not only the last), and falls back to the session graph for the last day if the history does not have it yet."""
    back = next((int(a) for a in sys.argv[2:] if a.isdigit() and len(a) < 6), 12)
    index_fill(back)
    arg = next((a for a in sys.argv[2:] if len(a) == 10), "")
    now = now_np(); d = dt.date.fromisoformat(arg) if arg else now.date()
    if not arg:
        if now.hour * 60 + now.minute < 10 * 60 + 30:
            d -= dt.timedelta(days=1)
        while d.weekday() >= 5:
            d -= dt.timedelta(days=1)
    try:
        index_day(d)   # skips every index that already has the day
    except Exception as e:
        print("index graph fallback skipped:", repr(e)[:100])


def cmd_daypatch():
    """Keeps the price archive current without the database and without rewriting hundreds of files: for every weekday since the last saved day, reads the exchange's price page
    for that date and appends every stock's open, high, low, close, change, shares and turnover to that month's file data/day/YYYY-MM.json.gz (one small file a day).
    `python feed.py daypatch [days back, default 12]`. Holidays return nothing and are skipped. derive.py then rebuilds the views from the archive plus these files."""
    import gzip
    back = next((int(a) for a in sys.argv[2:] if a.isdigit()), 12)
    os.makedirs("data/day", exist_ok=True)
    try:
        last = json.load(open("data/day/index.json")).get("last", "")
    except Exception:
        last = ""
    end = dt.datetime.strptime(trade_day(), "%Y-%m-%d").date()
    nn = now_np()
    if not os.environ.get("NP_DAY", "").strip() and end == nn.date() and nn.hour * 60 + nn.minute < 15 * 60 + 15:
        end -= dt.timedelta(days=1)   # today's session is still running: only a finished day is saved, a half day would stay in the archive
    # the newest saved day is read again (a day saved before the close would be partial), so start one day before it
    start = max(dt.date.fromisoformat(last) if last else end - dt.timedelta(days=back), end - dt.timedelta(days=back))
    d, added = start, 0
    while d <= end:
        if d.weekday() <= 4:
            try:
                raw = nepse.getPriceVolumeHistory(d.isoformat())
            except Exception as e:
                print("  ! %s: %r" % (d, e)); raw = []
            rows = raw.get("content", []) if isinstance(raw, dict) else (raw or [])
            new = []
            for r in rows:
                sy = str(pick(r, "symbol", default="")).upper()
                c = num(pick(r, "closePrice", "lastUpdatedPrice"))
                bd = str(pick(r, "businessDate", default=d.isoformat()))[:10]
                if not sy or c <= 0 or bd != d.isoformat():
                    continue
                prev = num(pick(r, "previousDayClosePrice", "previousClose"))
                new.append([bd, sy, num(pick(r, "openPrice")) or c, num(pick(r, "highPrice")) or c, num(pick(r, "lowPrice")) or c, c, round((c / prev - 1) * 100, 2) if prev else 0,
                            int(num(pick(r, "totalTradedQuantity"))), round(num(pick(r, "totalTradedValue")))])
            if new:
                p = "data/day/%s.json.gz" % d.isoformat()[:7]
                try:
                    doc = json.load(gzip.open(p, "rt")) if os.path.exists(p) else {"cols": ["d", "s", "o", "h", "l", "c", "chg", "qty", "amt"], "rows": []}
                except Exception:
                    doc = {"cols": ["d", "s", "o", "h", "l", "c", "chg", "qty", "amt"], "rows": []}
                have = {(x[0], x[1]): x for x in doc["rows"]}
                add = [x for x in new if have.get((x[0], x[1])) != x]
                keep = [x for x in doc["rows"] if (x[0], x[1]) not in {(y[0], y[1]) for y in new}]
                doc["rows"] = sorted(keep + new, key=lambda x: (x[0], x[1]))
                with gzip.open(p, "wt", encoding="utf-8", compresslevel=9) as g:
                    json.dump(doc, g, separators=(",", ":"))
                added += len(add)
            print("%s: %d stocks%s" % (d, len(new), "" if new else " (no trading, or nothing published yet)"))
            time.sleep(1)
        d += dt.timedelta(days=1)
    print("daypatch: %d rows added up to %s" % (added, end))
    try:
        index_fill(12)
        index_day(end)
    except Exception as e:
        print("index day skipped:", repr(e)[:120])


OFFICIAL = [
    ("debenture", "/api/nots/company/debentureAndBond?type=debenture"), ("bond", "/api/nots/company/debentureAndBond?type=bond"),
    ("debenture_all", "/api/nots/company/debentureAndBond?type="), ("margin", "/api/nots/company/margin-list"),
    ("brokers", "/api/nots/member?&size=500"), ("dealers", "/api/nots/member/dealer?&size=500"),
    ("notices", "/api/nots/news/notice/all?page=0&size=100"), ("news", "/api/nots/news/media/news-and-alerts?page=0&size=100"),
    ("press", "/api/nots/news/press-release?page=0&size=100"), ("disclosure", "/api/nots/news/companies/disclosure"),
    ("disclosure2", "/api/nots/application/corporate-disclosure"), ("company_news", "/api/nots/news/media/company-news"),
    ("classification", "/api/nots/security/classification?page=0&size=600"), ("promoters", "/api/nots/security/promoters?page=0&size=600"),
    ("holidays_2026", "/api/nots/holiday/list?year=2026"), ("holidays_2027", "/api/nots/holiday/list?year=2027"),
    ("marcap", "/api/nots/nepse-data/marcapbydate/?page=0&size=600"), ("sectorwise", "/api/nots/sectorwise"),
    ("tavg30", "/api/nots/nepse-data/trading-average?nDays=30"), ("summary_hist", "/api/nots/market-summary-history"),
    ("report_types", "/api/nots/report/report-types"), ("listing_info", "/api/web/listing-info"), ("book_close", "/api/nots/news/book-close/"),
]


def cmd_official():
    """Reads the exchange's own lists that the website shows (debentures and bonds, margin securities, brokers, stock dealers, notices, press releases, corporate disclosures,
    company classification, promoters, holidays, market capitalization, average price, reports) and saves each as data/official/<name>.json. `python feed.py official [name ...]`."""
    only = [a for a in sys.argv[2:] if not a.isdigit()]
    os.makedirs("data/official", exist_ok=True)
    for slug, path in OFFICIAL:
        if only and slug not in only:
            continue
        try:
            d = nepse.requestGETAPI(url=path)
        except Exception as e:
            print("%-14s FAILED %r" % (slug, e)); time.sleep(1); continue
        rows = d.get("content") if isinstance(d, dict) and isinstance(d.get("content"), list) else d
        shape = (type(rows).__name__ + (" x%d" % len(rows) if isinstance(rows, (list, dict)) else ""))
        first = rows[0] if isinstance(rows, list) and rows else rows
        keys = sorted(first.keys())[:24] if isinstance(first, dict) else str(first)[:80]
        print("%-14s %s keys=%s" % (slug, shape, keys))
        if isinstance(first, dict) and slug in ("notices", "marcap", "brokers"):
            print("   sample:", json.dumps(first, default=str)[:600])
        blob = json.dumps({"path": path, "d": now_np().strftime("%Y-%m-%d %H:%M"), "data": d}, default=str, separators=(",", ":"))
        open("data/official/%s.json" % slug, "w").write(blob)
        time.sleep(1)
    if not only or "reports" in only:
        try:
            reports()
        except Exception as e:
            print("reports FAILED", repr(e)[:100])


def reports():
    """The exchange's own weekly, monthly, annual and AGM reports (newest first) with the file address, saved as data/off/reports.json."""
    out = []
    for tid, label in ((1, "Weekly"), (2, "Monthly"), (3, "Annual"), (4, "AGM"), (5, "Other")):
        try:
            first = nepse.requestGETAPI(url="/api/web/report/reportByCategory/%d?page=0&size=100" % tid)
            pages = int(first.get("totalPages") or 1)
            rows = list(first.get("content") or [])
            for pg in range(max(0, pages - 2), pages):  # the list runs oldest first, so the newest are on the last pages
                if pg == 0:
                    continue
                try:
                    rows += nepse.requestGETAPI(url="/api/web/report/reportByCategory/%d?page=%d&size=100" % (tid, pg)).get("content") or []
                except Exception as e:
                    print("reports page", tid, pg, repr(e)[:80])
                time.sleep(1)
            seen = {}
            for r in rows:
                if r.get("id") and r.get("filePath"):
                    seen[r["id"]] = r
            for r in sorted(seen.values(), key=lambda r: str(r.get("publishedDate") or ""), reverse=True)[:40]:
                out.append({"k": label, "n": str(r.get("filename") or "")[:80], "t": str(r.get("description") or r.get("filename") or "")[:120], "d": str(r.get("publishedDate") or "")[:10], "f": r["filePath"]})
        except Exception as e:
            print("reports", tid, "FAILED", repr(e)[:100])
        time.sleep(1)
    if out:
        os.makedirs("data/off", exist_ok=True)
        json.dump({"updated": now_np().strftime("%Y-%m-%d"), "items": out}, open("data/off/reports.json", "w"), ensure_ascii=False, separators=(",", ":"))
    print("reports: %d files" % len(out))


def find_key(o, names):
    """First value found under any of the given (lower-case) key names, searching nested dictionaries."""
    if isinstance(o, dict):
        for k, v in o.items():
            if str(k).lower() in names and v not in (None, ""):
                return v
        for v in o.values():
            r = find_key(v, names)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find_key(v, names)
            if r is not None:
                return r
    return None


def cmd_shares():
    """Promoter and public shares of every company, from the exchange's own company details. `python feed.py shares NABIL` prints one company's raw fields to check."""
    only = [a.upper() for a in sys.argv[2:]]
    syms = only or sorted(s for s in sectors() if "/" not in s)
    rows, miss, shown = [], [], 0
    for s in syms:
        try:
            d = nepse.getCompanyDetails(s)
        except Exception:
            miss.append(s)
            continue
        if only or shown == 0:
            sec = d.get("security") if isinstance(d, dict) and isinstance(d.get("security"), dict) else d
            print("  %s fields: %s" % (s, sorted(sec.keys())[:60] if isinstance(sec, dict) else type(d).__name__))
            shown += 1
        p = num(find_key(d, {"promotershares"}))
        u = num(find_key(d, {"publicshares"}))
        li = num(find_key(d, {"stocklistedshares", "listedshares"}))
        if p > 0 or u > 0:
            rows.append({"symbol": s, "promoter": p, "public": u, "listed": li or p + u})
            if only or len(rows) <= 3:
                print("  %s -> promoter %s, public %s, listed %s" % (s, p, u, li))
        else:
            miss.append(s)
        time.sleep(0.15)
    if rows and not only:
        for i in range(0, len(rows), 150):
            send("shares", rows=rows[i:i + 150])
    print("shares: %d companies with a split%s, %d without (e.g. %s)" % (len(rows), " (check only, nothing stored)" if only else " stored", len(miss), ", ".join(miss[:6])))


def cmd_floorarchive():
    """Saves every trade of the day (symbol, buyer, seller, quantity, rate, amount, time) as one compressed file in this repository, under data/floor/.
    The files are free to keep and are read straight from GitHub by the Sanket floorsheet view, so nothing counts against the database's daily writes.
    The last 120 days are kept. Run it after 15:00 Nepal time, when the broker numbers have been released."""
    import gzip
    day = now_np().strftime("%Y-%m-%d")
    sheet = nepse.getFloorSheet() or []
    rows = []
    for t in sheet:
        r = floor_row(t)
        if r[0]:
            rows.append(r)
    # The trading day is the date inside the contract numbers (YYYYMMDD...), not today's date: run on a Saturday, NEPSE still serves Friday's trades.
    from collections import Counter
    ids = Counter(str(r[7])[:8] for r in rows if len(str(r[7])) >= 8 and str(r[7])[:8].isdigit())
    if ids:
        top = ids.most_common(1)[0][0]
        day = "%s-%s-%s" % (top[:4], top[4:6], top[6:8])
    if len(rows) < 1000 or not any(r[1] > 0 for r in rows):
        print("floorsheet not complete yet (%d trades, broker numbers %s); try again later" % (len(rows), "hidden" if not any(r[1] > 0 for r in rows) else "present"))
        sys.exit(1)
    os.makedirs("data/floor", exist_ok=True)
    body = json.dumps({"d": day, "cols": ["symbol", "buyer", "seller", "qty", "rate", "amount", "time", "id"], "rows": rows}, separators=(",", ":"))
    with gzip.open("data/floor/%s.json.gz" % day, "wt", encoding="utf-8", compresslevel=9) as f:
        f.write(body)
    kept = floor_index()
    print("floorsheet archived: %d trades for %s, %d days kept" % (len(rows), day, len(kept)))


def cmd_longhistory():
    """Ten years (NP_LONG_YEARS) of month-by-month lowest, highest and closing prices for every stock, from the public dataset
    github.com/Aabishkar2/nepse-data (one CSV per company, MIT licence). It feeds the pattern finder; only 120 small rows per stock are stored."""
    import csv, io
    years = int(os.environ.get("NP_LONG_YEARS", "10"))
    first_ym = "%04d-%02d" % (now_np().year - years, now_np().month)
    have = {}
    try:
        have = requests.get(API + "/api/np/have", timeout=30).json().get("months", {})
    except Exception as e:
        print("could not read what is already stored:", e)
    sec = sectors()
    try:
        turn = {r["symbol"]: r["t"] for r in today_rows()}
    except Exception:
        turn = {}
    order = sorted(sec, key=lambda s: (any(w in str(sec[s][1]).lower() for w in ("debenture", "mutual", "preference", "promoter", "fund")), -turn.get(s, 0), s))
    done = 0
    for s in order:
        if "/" in s or (have.get(s, 0) >= years * 12 * 0.6 and not os.environ.get("NP_FORCE")):
            continue
        try:
            r = requests.get(LONG_URL % s, timeout=40)
            if r.status_code != 200:
                continue
            months = {}
            recs = []
            for row in csv.DictReader(io.StringIO(r.text)):
                d = str(row.get("published_date") or row.get("date") or "")[:10]
                c, hi, lo = num(row.get("close")), num(row.get("high")), num(row.get("low"))
                if len(d) == 10 and c > 0:
                    pcv = row.get("per_change")
                    recs.append([d, c, hi or c, lo or c, num(pcv) if str(pcv or "").strip() not in ("", "None", "null") else None])
            recs.sort()
            # Bonus and right shares: NEPSE's percentage change is measured from an adjusted previous close, so when it does not match yesterday's close
            # the difference is a corporate action; every earlier price is scaled by it (the newest prices stay as they are).
            k, events = 1.0, 0
            raw = [x[1] for x in recs]  # unscaled closes: the check below must not see the scaling from later events
            for i in range(len(recs) - 1, 0, -1):
                c, pc_ = raw[i], recs[i][4]
                if pc_ is not None and abs(pc_) < 100:  # 0% on the day of a bonus is exactly the case to catch
                    implied_prev = c / (1 + pc_ / 100.0)
                    ratio = implied_prev / raw[i - 1]
                    if abs(ratio - 1) > 0.02 and 0.3 < ratio < 3:
                        k *= ratio; events += 1
                if k != 1.0:
                    recs[i - 1][1] *= k; recs[i - 1][2] *= k; recs[i - 1][3] *= k
            if events:
                print("  %s: %d bonus/right adjustments" % (s, events))
            for d, c, hi, lo, _pc in recs:
                ym = d[:7]
                if len(ym) != 7 or ym < first_ym:
                    continue
                m = months.setdefault(ym, {"symbol": s, "ym": ym, "lo": 0, "hi": 0, "c": c, "_d": ""})
                hi, lo = hi or c, lo or c
                m["hi"] = max(m["hi"], hi); m["lo"] = lo if not m["lo"] else min(m["lo"], lo)
                if d >= m["_d"]:
                    m["_d"], m["c"] = d, c
            rows = [{k: v for k, v in m.items() if k != "_d"} for m in sorted(months.values(), key=lambda m: m["ym"])]
            for i in range(0, len(rows), 400):
                send("monthly", rows=rows[i:i + 400])
            done += 1
            print(s, len(rows), "months")
        except Budget:
            print("Today's write budget is used up; the rest continues tomorrow.")
            return "budget"
        except Exception as e:
            print(s, "failed:", repr(e))
        time.sleep(0.2)
    print("Long history finished for", done, "stocks this run.")
    return "done"


def cmd_auto():
    """Runs by itself, every day, with nothing to press: live prices while the market is open (Monday to Friday 11:00-15:00), then the daily close
    (retried every 5 minutes until NEPSE releases the broker numbers), then the price history until the day's free budget is used."""
    global AUTO
    AUTO = True
    closed_day = hist_day = None
    close_tries = 0
    print("Auto mode started. Leave this window open (or let the scheduled task run it).")
    while True:
        try:
            n = now_np()
            trading = n.weekday() in (0, 1, 2, 3, 4)
            if market_open():
                cmd_live(until_close=True)
                continue
            if trading and n.time() > dt.time(15, 0) and closed_day != n.date():  # any time after 15:00 the same day, so a late start still saves the close
                try:
                    got = cmd_close()
                except Budget:
                    print("budget used up before the close could be saved; it will be saved tomorrow only if you run `close` again after 05:45")
                    got = -1
                close_tries += 1
                if got != 0 or close_tries >= 12:  # brokers stored, or an hour of tries
                    closed_day = n.date(); close_tries = 0
                    if os.environ.get("NP_EXIT_AFTER_CLOSE") == "1":
                        print("Close saved; finished for today.")
                        return
                else:
                    print("broker numbers not released yet; trying again in 5 minutes")
                    time.sleep(300)
                continue
            if os.environ.get("NP_EXIT_AFTER_CLOSE") == "1" and not market_open() and (closed_day == n.date() or not trading or n.time() < dt.time(10, 0) and False):
                print("Nothing left to do today; finished."); return
            if hist_day != n.date() and not market_open() and os.environ.get("NP_NO_HISTORY") != "1":
                print("Loading price history...")
                r = cmd_history()
                if r in ("done", "budget"):
                    hist_day = n.date()
                continue
        except Exception as e:
            print("auto: error:", repr(e), "- continuing in a minute")
        time.sleep(60)


def cmd_margin():
    """NEPSE's daily margin-trade disclosure (company by company: shares bought with broker loans and the amount), kept as data/margin/<month>.json.gz plus data/margin/index.json.
    The exchange does not publish broker or investor names. `python feed.py margin [YYYY-MM-DD]` reads from that day (default: the last 12 days); the last 3 days are always read again."""
    import re as _re, gzip
    os.makedirs("data/margin", exist_ok=True)
    arg = [a for a in sys.argv[2:] if _re.match(r"^\d{4}-\d{2}-\d{2}$", a)]
    end = now_np().date()
    start = dt.date.fromisoformat(arg[0]) if arg else end - dt.timedelta(days=12)
    idxp = "data/margin/index.json"
    idx = json.load(open(idxp)) if os.path.exists(idxp) else {"days": {}}
    d, got = start, 0
    while d <= end:
        ds = d.isoformat()
        if d.weekday() <= 4 and (ds not in idx["days"] or (end - d).days <= 3):
            rows, page = [], 0
            try:
                while True:
                    r = nepse.requestGETAPI(url="/api/margin/trades-report?page=%d&size=500&businessDate=%s" % (page, ds))
                    c = r.get("content") or []
                    rows += [x for x in c if str(x.get("businessDate") or ds)[:10] == ds]
                    if page + 1 >= int(r.get("totalPages") or 1) or not c: break
                    page += 1
            except Exception as e:
                print("%s: not read (%r)" % (ds, e)); d += dt.timedelta(days=1); time.sleep(1); continue
            if rows:
                p = "data/margin/%s.json.gz" % ds[:7]
                try: doc = json.load(gzip.open(p, "rt")) if os.path.exists(p) else {}
                except Exception: doc = {}
                doc.setdefault("cols", ["d", "s", "n", "t", "q", "a"])
                doc["rows"] = [x for x in doc.get("rows", []) if x[0] != ds] + [[ds, x.get("symbol"), x.get("securityName"), x.get("shareType"), int(num(x.get("quantity"))), round(num(x.get("amountInvested")), 2)] for x in rows]
                doc["rows"].sort(key=lambda x: (x[0], x[1] or ""))
                with gzip.open(p, "wt", encoding="utf-8", compresslevel=9) as g: json.dump(doc, g, separators=(",", ":"))
                idx["days"][ds] = {"n": len(rows), "q": sum(int(num(x.get("quantity"))) for x in rows), "a": round(sum(num(x.get("amountInvested")) for x in rows), 2)}
                got += 1
            print("%s: %d companies%s" % (ds, len(rows), "" if rows else " (nothing published, or a holiday)"))
            time.sleep(1)
        d += dt.timedelta(days=1)
    idx["updated"] = now_np().strftime("%Y-%m-%d %H:%M")
    idx["months"] = sorted({k[:7] for k in idx["days"]})
    json.dump(idx, open(idxp, "w"), separators=(",", ":"))
    print("margin: %d days read" % got)


def main():
    cmds = {"margin": cmd_margin, "probe": cmd_probe, "live": cmd_live, "close": cmd_close, "history": cmd_history, "fresh": cmd_fresh, "floor": cmd_floor, "auto": cmd_auto, "longhistory": cmd_longhistory, "fundamentals": cmd_fundamentals, "floorarchive": cmd_floorarchive, "events": cmd_events, "floorback": cmd_floorback, "openhist": cmd_openhist, "mfnav": cmd_mfnav, "flowhist": cmd_flowhist, "pricehist": cmd_pricehist, "shares": cmd_shares, "daypatch": cmd_daypatch, "indexday": cmd_indexday, "indexfill": lambda: index_fill(next((int(a) for a in sys.argv[2:] if a.isdigit()), 12)), "official": cmd_official}
    fn = cmds.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))
    try:
        fn()
    except Budget:
        # The database day-budget is used up. Every record is already saved in this repository, so this is a normal end, not a failure (no failure mail).
        print("::notice::Database budget used for today; the data is kept in the repository and goes to the database on a later day.")
    except SystemExit:
        raise
    except Exception as e:
        # A source site that is down or changed must not send a failure mail; the next run tries again.
        print("::warning::%s stopped early: %r" % (sys.argv[1] if len(sys.argv) > 1 else "", e))


if __name__ == "__main__":
    main()
