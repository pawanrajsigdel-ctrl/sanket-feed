"""Pre-open session (NEPSE opens orders at 10:30 and matches them at 10:45, trading starts at 11:00): keeps the order book of every stock during the pre-open window
and saves it for the website, so buy and sell orders can still be seen after 11:00. Free: runs on GitHub, nothing is written to the database.
Saves data/preopen/latest.json after every round and data/preopen/YYYY-MM-DD.json at the end."""
import datetime as dt, json, os, subprocess, sys, time

import preres

from nepse import Nepse

n = Nepse()
n.setTLSVerification(False)
try:
    import httpx
    n.client.timeout = httpx.Timeout(12.0, connect=6.0)
except Exception:
    pass
OUT = "data/preopen"
os.makedirs(OUT, exist_ok=True)


def now_np():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=5, minutes=45)


def num(v):
    try:
        return float(v)
    except Exception:
        return 0.0


def side(rows):
    return [[num(x.get("orderBookOrderPrice")), num(x.get("quantity")), num(x.get("orderCount"))] for x in rows or []]


def indicative(buy, sell):
    """The price a call auction would use: where the most shares can be matched (estimate from the levels NEPSE shows)."""
    prices = sorted({p for p, _, _ in buy} | {p for p, _, _ in sell})
    best = (0.0, 0.0)
    for p in prices:
        b = sum(q for bp, q, _ in buy if bp >= p)
        s = sum(q for sp, q, _ in sell if sp <= p)
        m = min(b, s)
        if m > best[1]:
            best = (p, m)
    return best


def status():
    try:
        return str((n.requestGETAPI(url="/api/nots/nepse-data/market-open") or {}).get("isOpen", ""))
    except Exception:
        return "?"


def symbols():
    try:
        return sorted(json.load(open("data/derived/symbols.json")))
    except Exception:
        return []


def push(msg):
    for i in range(4):
        r = subprocess.run("git add -A data/preopen && (git diff --staged --quiet || git commit -qm '%s') && git pull -q --rebase origin main && git push -q origin HEAD:main" % msg, shell=True, capture_output=True, text=True)
        if r.returncode == 0:
            return
        time.sleep(5 + 3 * i)


def hh(v):
    t = str(v or "")
    t = t.split("T")[-1] if "T" in t else t.split(" ")[-1]
    return t[:8]


DIAG = {"launched": "", "rounds": []}


def raw(v, k=420):
    try:
        return json.dumps(v, default=str)[:k]
    except Exception:
        return str(v)[:k]


def diag(stamp, st):
    """Keeps a plain record of what NEPSE answered during the session, so we can see which feeds really carry pre-open information."""
    row = {"t": stamp, "st": st}
    for s in ("NABIL", "NICA", "NTC"):
        try:
            d = n.getSymbolMarketDepth(s) or {}
            row["depth_" + s] = raw({k: d.get(k) for k in ("totalBuyQty", "totalSellQty")}) + " " + raw((d.get("marketDepth") or {}).get("buyMarketDepthList"), 160)
        except Exception as e:
            row["depth_" + s] = "error " + repr(e)[:80]
    try:
        row["market"] = raw(n.requestGETAPI(url="/api/nots/nepse-data/market-open"), 160)
    except Exception as e:
        row["market"] = "error " + repr(e)[:80]
    DIAG["rounds"].append(row)
    json.dump(DIAG, open(OUT + "/diag.json", "w"), separators=(",", ":"))


def matched(day):
    """After 10:45 the matched pre-open orders sit on the floor sheet stamped before 11:00. Fetching the sheet now is small (about 100 trades)."""
    sheet = n.getFloorSheet() or []
    if sheet:
        print("floor sheet sample:", json.dumps(sheet[-1], default=str)[:700], flush=True)
    tr = []
    for t in sheet:
        try:
            tr.append((str(t.get("stockSymbol") or t.get("symbol") or "").upper(), int(num(t.get("buyerMemberId") or 0)), int(num(t.get("sellerMemberId") or 0)),
                       num(t.get("contractQuantity")), num(t.get("contractRate")), num(t.get("contractAmount")), hh(t.get("tradeTime") or t.get("contractTime") or "")))
        except Exception:
            continue
    res = preres.build(day, tr)
    res["asof"] = now_np().strftime("%H:%M:%S")
    res["sheet"] = len(sheet)
    return res


def main():
    day = now_np().strftime("%Y-%m-%d")
    TEST = os.environ.get("NP_PREOPEN_TEST") == "1"
    if now_np().weekday() > 4 and not TEST:
        print("weekend, nothing to do"); return
    syms, live, rounds, rows_by = symbols(), [], [], {}
    if os.environ.get("NP_RESULT_ONLY") == "1":
        res = matched(day)
        print("result only:", res["stocks"], "stocks", res["trades"], "trades of", res["sheet"], "on the sheet")
        if res["trades"]:
            preres.save(res); json.dump(res, open(OUT + "/result.json", "w"), separators=(",", ":")); push("Pre-open result %s" % day)
        return
    start_wait = dt.datetime.combine(now_np().date(), dt.time(10, 28))
    while now_np() < start_wait and not TEST:
        time.sleep(20)
    DIAG["launched"] = now_np().strftime("%H:%M:%S")
    rnd, opened, got_res, res_n = 0, 0, False, 0
    while True:
        t = now_np()
        st = status()
        if st.upper() == "OPEN":
            opened += 1
        if TEST and rnd >= 1:
            break
        if not TEST and (t.time() >= dt.time(10, 58) or res_n >= 3):
            break
        if t.time() >= dt.time(10, 46) and not TEST:
            # the matching has happened: read the matched orders from the floor sheet
            try:
                res = matched(day)
                if res["trades"]:
                    preres.save(res); json.dump(res, open(OUT + "/result.json", "w"), separators=(",", ":")); got_res = True; res_n += 1
                    print(now_np().strftime("%H:%M:%S"), "pre-open result:", res["stocks"], "stocks", res["trades"], "trades", "of", res["sheet"], "on the sheet", flush=True)
            except Exception as e:
                print("result failed", repr(e)[:200], flush=True)
            diag(now_np().strftime("%H:%M:%S"), st)
            push("Pre-open result %s" % day)
            time.sleep(45)
            continue
        if rnd >= 2 and not rows_by:
            # NEPSE shows no pre-open orders (checked every day in diag.json); do not hammer it, just keep the record and wait for the 10:45 match
            rnd += 1; diag(now_np().strftime("%H:%M:%S"), st); time.sleep(60); continue
        targets = syms[:60] if TEST else syms if rnd == 0 else [s for s in syms if s in rows_by or rnd % 4 == 0]
        t0, got = time.time(), 0
        for s in targets:
            try:
                d = n.getSymbolMarketDepth(s) or {}
            except Exception:
                continue
            md = d.get("marketDepth", {})
            buy, sell = side(md.get("buyMarketDepthList")), side(md.get("sellMarketDepthList"))
            bq, sq = num(d.get("totalBuyQty")), num(d.get("totalSellQty"))
            if not buy and not sell and not bq and not sq:
                rows_by.pop(s, None)
                continue
            ip, iv = indicative(buy, sell)
            rows_by[s] = {"s": s, "bq": bq, "sq": sq, "buy": buy[:6], "sell": sell[:6], "ip": ip, "iv": iv}
            got += 1
        rnd += 1
        diag(now_np().strftime("%H:%M:%S"), st)
        stamp = now_np().strftime("%H:%M:%S")
        rounds.append({"t": stamp, "st": st, "n": len(rows_by), "bq": sum(r["bq"] for r in rows_by.values()), "sq": sum(r["sq"] for r in rows_by.values())})
        snap = {"day": day, "t": stamp, "status": st, "round": rnd, "rounds": rounds[-12:], "rows": sorted(rows_by.values(), key=lambda r: -(r["bq"] + r["sq"]))}
        json.dump(snap, open(OUT + "/latest.json", "w"), separators=(",", ":"))
        print(stamp, "status", st, "stocks with orders", len(rows_by), "round %d took %.0fs" % (rnd, time.time() - t0), flush=True)
        if TEST:
            print("TESTROW", json.dumps(snap["rows"][:3])[:900]); continue
        push("Pre-open %s %s" % (day, stamp))
        if time.time() - t0 < 40:
            time.sleep(40)
    if rows_by and not TEST:
        json.dump(snap, open("%s/%s.json" % (OUT, day), "w"), separators=(",", ":"))
        try:
            idx = json.load(open(OUT + "/index.json"))
        except Exception:
            idx = []
        if day not in idx:
            idx = sorted(idx + [day], reverse=True)[:60]
            json.dump(idx, open(OUT + "/index.json", "w"))
        # keep about 60 days
        for f in sorted(os.listdir(OUT)):
            if f[:4].isdigit() and f[:10] not in idx:
                os.remove(os.path.join(OUT, f))
        push("Pre-open %s final" % day)
    print("done")


if __name__ == "__main__":
    main()
