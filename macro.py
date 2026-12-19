"""Everyday economy numbers for Sanket, read from official/public pages and kept as dated files in data/macro/.
python macro.py probe   prints what sources return (nothing stored)
python macro.py         updates data/macro/*.json (each source on its own, a failure keeps the old file)"""
import datetime as dt, gzip, json, os, re, sys, requests
UA = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}
OUT = "data/macro"; os.makedirs(OUT, exist_ok=True)
def get(u, **k):
    import time
    for i in range(3):
        try: return requests.get(u, headers=UA, timeout=45, **k)
        except Exception:
            if i == 2: raise
            time.sleep(6)
def load(n, d):
    try: return json.load(open(f"{OUT}/{n}"))
    except Exception: return d
def savegz(n, o):
    with gzip.open(f"{OUT}/{n}", "wt", encoding="utf-8") as f: json.dump(o, f, ensure_ascii=False, separators=(",", ":"))
def loadgz(n, d):
    try:
        with gzip.open(f"{OUT}/{n}", "rt", encoding="utf-8") as f: return json.load(f)
    except Exception: return d
def save(n, o):
    json.dump(o, open(f"{OUT}/{n}", "w"), ensure_ascii=False, separators=(",", ":"))

def forex(backfill=False):
    """Nepal Rastra Bank daily buying/selling rates (official API). Stored per day: {ISO3:[buy,sell,unit]}."""
    old = loadgz("forex.json.gz", {"days": {}}); days = old.get("days", {})
    today = dt.date.today(); start = dt.date(2023, 1, 1) if (backfill or not days) else today - dt.timedelta(days=20)
    cur = start; got = 0
    while cur <= today:
        end = min(cur + dt.timedelta(days=89), today)
        page = 1
        while True:
            j = get(f"https://www.nrb.org.np/api/forex/v1/rates?page={page}&per_page=100&from={cur}&to={end}").json()
            pl = (j.get("data") or {}).get("payload") or []
            for p in pl:
                r = {}
                for x in p.get("rates", []):
                    try: r[x["currency"]["iso3"]] = [float(x["buy"]), float(x["sell"]), int(x["currency"]["unit"])]
                    except Exception: pass
                if r and p.get("date"): days[p["date"]] = r; got += 1
            pg = (j.get("data") or {}).get("pagination") or {}
            if len(pl) < 100 or page >= int(pg.get("pages", page) or page): break
            page += 1
        cur = end + dt.timedelta(days=1)
    if not days: raise RuntimeError("no forex days")
    keep = sorted(days)[-1500:]
    savegz("forex.json.gz", {"source": "Nepal Rastra Bank, daily foreign exchange rates (nrb.org.np)", "updated": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), "days": {k: days[k] for k in keep}})
    return f"forex {len(keep)} days (+{got} read), latest {keep[-1]}"

def gold():
    """FENEGOSIDA (Federation of Nepal Gold and Silver Dealers' Association) daily base rates, from the association's own site API."""
    old = load("gold.json", {"days": {}}); days = old.get("days", {})
    rows = get("https://api.fenegosida.org/api/website/v1/Dashboard/today").json()
    if not isinstance(rows, list) or not rows: raise RuntimeError("no gold rows")
    d = str(rows[0]["todayDate"])[:10]; pd = str(rows[0]["yestardayDate"])[:10]; t, y = {}, {}
    for r in rows:
        n = r["rateType"]; k = ("gold" if ("सुन" in n and "तेजाबी" not in n) else "silver" if "चाँदी" in n else None)
        if not k: continue
        k += "_10g" if "१० ग्राम" in n else "_tola" if "तोला" in n else ""
        if k.endswith("_10g") or k.endswith("_tola"): t[k] = float(r["todayBaseRatePerGram"]); y[k] = float(r["yestardayBaseRatePerGram"])
    if not t: raise RuntimeError("could not read gold names")
    days[d] = t
    if pd not in days: days[pd] = y
    keep = sorted(days)[-1500:]
    save("gold.json", {"source": "FENEGOSIDA, Federation of Nepal Gold and Silver Dealers' Association (fenegosida.org). Hallmark gold and silver, Rs per 10 grams and per tola.", "updated": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), "days": {k: days[k] for k in keep}})
    return f"gold {len(keep)} days, latest {d}: {t}"

MON = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
def inflation():
    """Latest year-on-year consumer price inflation from NRB's monthly 'Current Macroeconomic and Financial Situation' report (official PDF)."""
    import subprocess, tempfile
    t = dt.date.today(); y = t.year if t.month >= 7 else t.year - 1; fy = f"{y}-{(y + 1) % 100:02d}"
    words = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
    links = []
    mos = [(t.year, t.month)]; yy, mm = t.year, t.month
    for _ in range(2): mm -= 1; yy, mm = (yy - 1, 12) if mm == 0 else (yy, mm); mos.append((yy, mm))
    for n in range(12, 0, -1):
        for (yy, mm) in mos:
            u = f"https://www.nrb.org.np/contents/uploads/{yy}/{mm:02d}/Current-Macroeconomic-and-Financial-Situation-EnglishBased-on-{words[n - 1].capitalize()}-{'Month' if n == 1 else 'Months'}-data-of-{fy.replace('-', '.')}.pdf"
            try:
                r = get(u)
                if r.status_code == 200 and r.content[:4] == b"%PDF": links.append(u); break
            except Exception: pass
        if len(links) >= 2: break
    print("report pages", links)
    found = {}
    for l in links:
        pdfs = [l]
        print("pdfs", pdfs[:3])
        for u in pdfs[:1]:
            b = get(u).content; f = tempfile.mktemp(suffix=".pdf"); open(f, "wb").write(b)
            from pypdf import PdfReader
            txt = re.sub(r"\s+", " ", " ".join((p.extract_text() or "") for p in PdfReader(f).pages[:6]))
            for m in re.finditer(r"consumer price inflation[^.]{0,120}?(\d+\.\d+) percent in (mid-)?([A-Za-z]+) (\d{4})", txt, re.I):
                mo = m.group(3).lower()
                if mo in MON: found.setdefault(f"{m.group(4)}-{MON.index(mo) + 1:02d}", float(m.group(1)))
            for m in re.finditer(r"[Gg]ross foreign exchange reserves stood at Rs\.? ?([\d,\.]+) billion", txt):
                found.setdefault("reserves_npr_bn_" + os.path.basename(u), float(m.group(1).replace(",", "")))
    print("found", found)
    cpi = {k: v for k, v in found.items() if not k.startswith("reserves")}
    if not cpi: raise RuntimeError("no CPI read")
    old = load("inflation.json", {"cpi": {}}); c = old.get("cpi", {}); c.update(cpi)
    save("inflation.json", {"source": "Nepal Rastra Bank, Current Macroeconomic and Financial Situation (monthly report). Year-on-year consumer price inflation at mid-month.", "updated": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), "cpi": dict(sorted(c.items()))})
    return f"inflation {sorted(c.items())[-3:]}"

WORLD = [("^GSPC", "S&P 500", "US"), ("^DJI", "Dow Jones", "US"), ("^IXIC", "Nasdaq", "US"), ("^FTSE", "FTSE 100", "UK"), ("^GDAXI", "DAX", "Germany"), ("^N225", "Nikkei 225", "Japan"), ("^HSI", "Hang Seng", "Hong Kong"), ("000001.SS", "Shanghai Composite", "China"), ("^BSESN", "Sensex", "India"), ("^NSEI", "Nifty 50", "India"), ("BZ=F", "Brent crude oil", "USD a barrel"), ("CL=F", "WTI crude oil", "USD a barrel"), ("DX-Y.NYB", "US dollar index", "index")]
def world():
    """World share indices, oil, gold and the dollar index: daily closes for one year, from Yahoo Finance's public chart data."""
    import urllib.parse, time
    old = loadgz("world.json.gz", {"rows": {}}); rows = old.get("rows", {}); ok = 0
    for sym, name, where in WORLD:
        try:
            j = get("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym) + "?range=1y&interval=1d").json()
            r = j["chart"]["result"][0]; ts = r["timestamp"]; cl = r["indicators"]["quote"][0]["close"]; m = r["meta"]
            pts = [(dt.datetime.utcfromtimestamp(t + m.get("gmtoffset", 0)).strftime("%Y-%m-%d"), c) for t, c in zip(ts, cl) if c is not None]
            if len(pts) < 20: raise RuntimeError("too few days")
            rows[sym] = {"name": name, "where": where, "cur": m.get("currency"), "d": [p[0] for p in pts], "c": [round(p[1], 2) for p in pts]}; ok += 1
        except Exception as e: print("  world skip", sym, str(e)[:100])
        time.sleep(1.2)
    for k in ("GC=F", "SI=F"): rows.pop(k, None)  # futures quotes did not match NRB and Nepal dealer prices; local gold comes from FENEGOSIDA
    if not ok: raise RuntimeError("no world rows")
    savegz("world.json.gz", {"source": "Yahoo Finance public chart data (finance.yahoo.com). Daily closes; delayed.", "updated": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"), "rows": rows})
    return f"world {ok}/{len(WORLD)} read"

def probe():
    d = dt.date.today(); f = (d - dt.timedelta(days=3)).isoformat()
    j = get(f"https://www.nrb.org.np/api/forex/v1/rates?page=1&per_page=100&from={f}&to={d}").json()
    print("forex keys", list((j.get("data") or {}).keys()), "pagination", (j.get("data") or {}).get("pagination"), "n", len((j.get("data") or {}).get("payload") or []))
    # find the gold dealers' API inside their single-page app
    h = get("https://fenegosida.org/").text; print("scripts", re.findall(r'src="([^"]+\.js)"', h))
    for s in re.findall(r'src="([^"]+\.js)"', h)[:2]:
        js = get("https://fenegosida.org" + s).text; print("js", s, len(js))
        for m in sorted(set(re.findall(r'https?://[A-Za-z0-9_./:\-]+', js)))[:40]: print("  url", m)
        for m in sorted(set(re.findall(r'["\'](/api/[A-Za-z0-9_./\-?=&]+)["\']', js)))[:30]: print("  path", m)
    for name, u in [("ss_gold", "https://www.sharesansar.com/gold-silver"), ("ss_gold2", "https://www.sharesansar.com/gold-silver-rates"), ("noc", "https://noc.org.np/retailprice"), ("hamro", "https://www.hamropatro.com/gold")]:
        try:
            r = get(u); b = re.sub(r"\s+", " ", re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", " ", r.text)); print("=====", name, r.status_code, len(r.text)); print(re.sub(r"<[^>]+>", " ", b)[:700])
        except Exception as e: print("=====", name, "ERR", str(e)[:120])

def probe3():
    base = "https://www.nrb.org.np/category/current-macroeconomic-situation/current-macroeconomic-situation-engl/"
    h = get(base).text; allh = list(dict.fromkeys(re.findall(r'href="([^"]+)"', h)))
    print("n hrefs", len(allh)); print("red hrefs", [x for x in allh if "/red/" in x][:10]); print("pdf hrefs", [x for x in allh if ".pdf" in x.lower()][:10])
    f = get(base + "feed/").text; print("feed", len(f), re.findall(r"<link>([^<]+)</link>", f)[:6])
def probe4():
    for n, u in [("yahoo_spx", "https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=5d&interval=1d"), ("yahoo_nifty", "https://query1.finance.yahoo.com/v8/finance/chart/%5ENSEI?range=5d&interval=1d"), ("stooq_spx", "https://stooq.com/q/d/l/?s=%5Espx&i=d"), ("stooq_nifty", "https://stooq.com/q/d/l/?s=%5Enifty&i=d")]:
        try:
            r = get(u); print("=====", n, r.status_code, len(r.text)); print(r.text[:500])
        except Exception as e: print("=====", n, "ERR", str(e)[:150])
def probe2():
    for p in ["/api/website/v1/Dashboard/today", "/api/website/v1/Dashboard/history", "/api/website/v1/Dashboard/Today", "/api/website/v1/Website/GetLatest"]:
        try:
            r = get("https://api.fenegosida.org" + p); print("=====", p, r.status_code, len(r.text)); print(r.text[:1500])
        except Exception as e: print("=====", p, "ERR", str(e)[:120])
    h = get("https://fenegosida.org/").text; s = re.findall(r'src="([^"]+\.js)"', h)[0]; js = get("https://fenegosida.org" + s).text
    for m in sorted(set(re.findall(r'["\'](/api/[A-Za-z0-9_./\-?=&{}$]*(?:ate|istory|old|ilver|rice)[A-Za-z0-9_./\-?=&{}$]*)["\']', js))): print("  gp", m)
    for m in re.finditer(r'.{80}Dashboard/today.{200}', js): print("  ctx", m.group(0)[:300])

def money():
    """Interest rates from NRB's monthly report, Table 5 (official PDF): 91-day T-bill, interbank, base, deposit and lending rates, this month and a year earlier. '-' means no figure that month."""
    out = None
    for u, txt in report_txt(2, 12):
        r = parse_money(txt)
        if r: r["url"] = u; out = r; break
    if not out: raise RuntimeError("no Table 5 read")
    out["source"] = "Nepal Rastra Bank, Current Macroeconomic and Financial Situation (monthly report)"; out["updated"] = dt.date.today().isoformat()
    save("money.json", out); return out["now"]
def parse_money(txt):
    m = re.search(r"Table 5: Weighted Average Interest Rate \(percent\) Types Mid- ?([A-Za-z]+) (\d{4}) Mid- ?([A-Za-z]+) (\d{4})(.*?)(?:Current Macroeconomic|Table 6|$)", txt)
    if not m: return None
    cur = None; rows = {}
    for g in re.finditer(r"(91-days? Treasury bills? rate|Interbank rate of BFIs|Base Rate Commercial Banks|Deposit Rate Commercial Banks|Lending Rate Commercial Banks|Development Banks|Finance Companies) (\d+\.\d+|-) (\d+\.\d+|-)", m.group(5)):
        lab = g.group(1); v = [None if x == "-" else float(x) for x in (g.group(2), g.group(3))]
        if lab.startswith("91"): rows["tbill91"] = v
        elif lab.startswith("Interbank"): rows["interbank"] = v
        elif lab.startswith("Base"): cur = "base"; rows["base_cb"] = v
        elif lab.startswith("Deposit"): cur = "deposit"; rows["deposit_cb"] = v
        elif lab.startswith("Lending"): cur = "lending"; rows["lending_cb"] = v
        elif cur: rows[f"{cur}_{'db' if lab.startswith('Dev') else 'fc'}"] = v
    need = {"tbill91", "interbank", "base_cb", "deposit_cb", "lending_cb", "lending_fc", "deposit_db"}
    if not need <= set(rows): return None
    return {"ago": f"mid-{m.group(1)} {m.group(2)}", "now_label": f"mid-{m.group(3)} {m.group(4)}", "now": {k: v[1] for k, v in rows.items()}, "yearago": {k: v[0] for k, v in rows.items()}}

def report_txt(maxpages=2, pages=10):
    """Text of the latest NRB monthly 'Current Macroeconomic and Financial Situation' reports (official PDFs found by their file-name pattern)."""
    import tempfile
    from pypdf import PdfReader
    t = dt.date.today(); y = t.year if t.month >= 7 else t.year - 1; fy = f"{y}-{(y + 1) % 100:02d}"
    words = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
    mos = [(t.year, t.month)]; yy, mm = t.year, t.month
    for _ in range(2): mm -= 1; yy, mm = (yy - 1, 12) if mm == 0 else (yy, mm); mos.append((yy, mm))
    out = []
    for n in range(12, 0, -1):
        for (yy, mm) in mos:
            u = f"https://www.nrb.org.np/contents/uploads/{yy}/{mm:02d}/Current-Macroeconomic-and-Financial-Situation-EnglishBased-on-{words[n - 1].capitalize()}-{'Month' if n == 1 else 'Months'}-data-of-{fy.replace('-', '.')}.pdf"
            try:
                r = get(u)
                if r.status_code == 200 and r.content[:4] == b"%PDF":
                    f = tempfile.mktemp(suffix=".pdf"); open(f, "wb").write(r.content)
                    out.append((u, re.sub(r"\s+", " ", " ".join((p.extract_text() or "") for p in PdfReader(f).pages[:pages])))); break
            except Exception: pass
        if len(out) >= maxpages: break
    return out
def probe5():
    for u, txt in report_txt(1, 12):
        i = txt.find("Table 5: Weighted Average Interest Rate"); print("TABLE5", txt[i:i + 700])
        i = txt.find("weighted average interbank rate among the BFIs stood"); print("IB", txt[i:i + 420])
        i = txt.find("weighted average deposit rate of commercial banks stood"); print("DEP", txt[i:i + 300])
def probe5_old():
    for u, txt in report_txt(1, 12):
        print("REPORT", u, len(txt))
        for m in re.finditer(r"[^.]*(interbank|treasury bill|deposit rate|lending rate|base rate|T-bill|open market|repo|standing liquidity|outright)[^.]*\.", txt, re.I):
            print("  >", m.group(0).strip()[:420])

if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    if a == "probe": probe(); sys.exit(0)
    if a == "probe4": probe4(); sys.exit(0)
    if a == "probe5": probe5(); sys.exit(0)
    if a == "probe3": probe3(); sys.exit(0)
    if a == "probe2": probe2(); sys.exit(0)
    for name, fn in [("forex", lambda: forex(a == "backfill")), ("gold", gold), ("inflation", inflation), ("money", money), ("world", world)]:
        try: print(name, "->", fn())
        except Exception as e: print(name, "FAILED, old file kept:", str(e)[:200])
