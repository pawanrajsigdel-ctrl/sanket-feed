"""Promoter lock-in status of every stock, worked out each night from three real sources (no guessing, every line says which one it used):
 1. the rule: promoter shares of IPO companies are locked for 3 years from the IPO allotment (Securities Registration and Issue Regulation 2073, section 38; banks, finance, microfinance and insurance follow their own regulator, so no date is given);
 2. the first trading day of the stock (data/derived/ipostudy.json): allotment comes 3 to 8 weeks before it, so the lock-in has certainly ended 3 years after listing, and is probably over up to ~75 days earlier;
 3. the exchange's own lock-in notices (data/off/cn): since Dec 2023 a company must announce the end 30 days ahead; the notices we saw were posted 32 to 38 days before the end.
Also measures what the price did around past promoter lock-in ends (notice-based dates only). Writes data/derived/lockstatus.json."""
import glob, gzip, json, os, re, statistics, datetime as dt, bisect
TODAY = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(minutes=345)).date()
SY = json.load(open("data/derived/symbols.json"))
IPO = json.load(open("data/derived/ipostudy.json"))["rows"]
try: SH = json.load(gzip.open("data/shares.json.gz", "rt")).get("rows", {})
except Exception: SH = {}
REG = {"Commercial Banks", "Development Banks", "Finance", "Microfinance", "Life Insurance", "Non Life Insurance"}
D = lambda s: dt.date.fromisoformat(s)
def plus_years(d, n):
    try: return d.replace(year=d.year + n)
    except ValueError: return d.replace(year=d.year + n, day=28)
notes = {}; seen = set()
for f in sorted(glob.glob("data/off/cn/20*.json")):
    try: rows = json.load(open(f))
    except Exception: continue
    for r in rows:
        t = r[2] or ""
        if not (r[5] == "Lock-in ends" or re.search(r"lock", t, re.I)): continue
        if re.search(r"mutual|म्युचुअल|सामूहिक", t + " " + (r[3] or ""), re.I): continue   # mutual fund shares are a different lock-in
        k = (r[0], r[1], t)
        if k in seen: continue
        seen.add(k); notes.setdefault(r[0], []).append((r[1], re.sub(r"\s*\[[A-Z0-9]+\]\s*$", "", t)[:100]))
# ---- price reaction around past promoter lock-in ends (notice-based dates only)
px = {}
for p in sorted(glob.glob("data/day/20*.json.gz")):
    for r in json.load(gzip.open(p, "rt"))["rows"]:
        if r[5]: px.setdefault(r[1], {})[r[0]] = float(r[5])
conv = {}   # bank / insurer notices saying promoter shares were converted into ordinary ones (the only way they become free to sell)
cs = set()
for f in sorted(glob.glob("data/off/cn/20*.json")):
    try: rows = json.load(open(f))
    except Exception: continue
    for r in rows:
        tt = r[2] or ""
        if re.search(r"conver", tt, re.I) and re.search(r"promoter|share", tt, re.I) and not re.search(r"mutual|convertible|debenture", tt, re.I) and (r[0], r[1], tt) not in cs:
            cs.add((r[0], r[1], tt)); conv.setdefault(r[0], []).append([r[1], re.sub(r"\s*\[[A-Z0-9]+\]\s*$", "", tt)[:110]])
out = {}
for s, v in SY.items():
    sec = v.get("s") or ""; ip = IPO.get(s); lst = ip[0] if ip else (min(px[s]) if px.get(s) else None)
    if sec == "Mutual Fund" or re.search(r"\d$", s) or not lst or s not in SH: out[s] = {"st": "reg" if sec in REG else "na", "sec": sec}; continue
    L = D(lst); rule_end = plus_years(L, 3); early = rule_end - dt.timedelta(days=75)
    near = [n for n in notes.get(s, []) if rule_end - dt.timedelta(days=200) <= D(n[0]) <= rule_end + dt.timedelta(days=500)]
    row = {"st": "", "sec": sec, "listed": lst, "rule_end": rule_end.isoformat()}
    if sec in REG: row["reg"] = 1
    if near:
        n = max(near); nd = D(n[0]); lo, hi = nd + dt.timedelta(days=30), nd + dt.timedelta(days=45)
        row.update({"nd": n[0], "nt": n[1], "lo": lo.isoformat(), "hi": hi.isoformat(), "basis": "notice"})
        row["st"] = "ended" if TODAY >= hi else ("ending" if TODAY >= lo else "locked")
        if TODAY >= hi: row["when"] = lo.isoformat()
    else:
        row.update({"lo": early.isoformat(), "hi": rule_end.isoformat(), "basis": "rule"})
        row["st"] = "ended" if TODAY >= rule_end else ("ending" if TODAY >= early else "locked")
    if sec in REG and row["st"] in ("ended", "ending"): row["time_end"] = row["st"]; row["st"] = "restricted"   # banks, finance, microfinance, insurers: promoter shares stay a separate class after the 3 years; selling needs the regulator's approval
    if sec in REG and conv.get(s): row["conv"] = conv[s][-3:]
    out[s] = row
# ---- bonus shares on the way: a bonus whose ex-date is recent but whose shares the exchange has not yet added to the company's share count
try: ADJ0 = json.load(gzip.open("data/adj/all.json.gz", "rt")).get("rows", {})
except Exception: ADJ0 = {}
for s, evs in ADJ0.items():
    sh = SH.get(s)
    if not sh or s not in out: continue
    for e in evs:
        if e[2] != "bonus" or not e[6] or (TODAY - D(e[0])).days > 90 or D(e[0]) > TODAY + dt.timedelta(days=1): continue
        if not sh.get("asof") or e[0] < sh["asof"]: continue   # the count was taken after the ex-date: the bonus is already in it (or was listed earlier)
        pct = round(e[6] * 100, 4)
        out[s]["bonus"] = {"pct": pct, "ex": e[0], "asof": sh.get("asof"), "listed": sh.get("listed"), "promoter": sh.get("promoter"), "public": sh.get("public")}
# ---- promoter-class tickers (HIDCLP, SGICP ...): the company released those promoter shares and NEPSE trades them freely under their own symbol
try: TB = json.load(open("data/derived/stocktable.json")).get("rows", {})
except Exception: TB = {}
for k, v in TB.items():
    if v.get("ty") != "Promoter or other share" or not k.endswith("P"): continue
    base = k[:-1]
    out[k] = {"st": "traded", "sec": v.get("sec") or "", "base": base if base in TB else None, "since": v.get("since")}
    if base in out: out[base]["ptick"] = k; out[base]["psince"] = v.get("since")
idx = {r[0]: float(r[4]) for r in json.load(gzip.open("data/index/NEPSE.json.gz", "rt"))["rows"]}
ADJ = json.load(gzip.open("data/adj/all.json.gz", "rt")).get("rows", {})
def series(sym):
    d = px.get(sym); 
    if not d: return None
    days = sorted(d); c = [d[x] for x in days]
    for ev in ADJ.get(sym, []):          # earlier prices are scaled by the bonus/right factor so the drop is not counted as a fall
        e, f = ev[0], ev[1]
        for i in range(len(days)):
            if days[i] < e: c[i] *= f
    return days, c
ixd = sorted(idx); ixc = [idx[x] for x in ixd]
def at(days, c, day, off):
    i = bisect.bisect_left(days, day)
    j = i + off
    return (c[j], days[j]) if 0 <= j < len(days) and i < len(days) else None
ev = []
for s, r in out.items():
    if r.get("basis") != "notice" or r["st"] != "ended": continue
    sr = series(s)
    if not sr: continue
    days, c = sr; e = r["lo"]
    row = {"s": s, "d": e}
    ok = True
    for name, off in (("pre", -20), ("p20", 20), ("p60", 60)):
        a = at(days, c, e, 0); b = at(days, c, e, off)
        if not a or not b: row[name] = None; continue
        x, y = (b[0], a[0]) if off < 0 else (a[0], b[0])
        row[name] = round((y / x - 1) * 100, 1)
        ia = at(ixd, ixc, e, 0); ib = at(ixd, ixc, e, off)
        row[name + "x"] = round((((ib[0] / ia[0]) if off > 0 else (ia[0] / ib[0])) - 1) * 100, 1) if ia and ib else None
    ev.append(row)
def agg(k):
    v = [e[k] for e in ev if e.get(k) is not None]; x = [e[k] - e[k + "x"] for e in ev if e.get(k) is not None and e.get(k + "x") is not None]
    return {"n": len(v), "med": round(statistics.median(v), 1) if v else None, "neg": round(sum(1 for a in v if a < 0) / len(v) * 100) if v else None, "rel": round(statistics.median(x), 1) if x else None}
react = {"n": len(ev), "pre": agg("pre"), "p20": agg("p20"), "p60": agg("p60"), "events": sorted(ev, key=lambda e: e["d"], reverse=True)[:80]}
os.makedirs("data/derived", exist_ok=True)
json.dump({"updated": TODAY.isoformat(), "rows": out, "react": react}, open("data/derived/lockstatus.json", "w"), separators=(",", ":"))
import collections
print("status", collections.Counter(r["st"] for r in out.values()), "events", len(ev), "p20", react["p20"], "p60", react["p60"], "pre", react["pre"])
for s in ("JOSHI", "PHCL", "MCHL", "MKCL", "NABIL", "HDL", "SPHL"): print(s, out.get(s))
