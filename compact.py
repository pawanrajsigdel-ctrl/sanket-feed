"""Turns the raw official lists in data/official into small files for the website: data/off/*.json. Run after `feed.py official`."""
import json, os, re, html

os.makedirs("data/off", exist_ok=True)


def raw(n):
    try:
        d = json.load(open("data/official/%s.json" % n))["data"]
    except Exception:
        return []
    if isinstance(d, dict):
        return d.get("content") if isinstance(d.get("content"), list) else d
    return d


def txt(s, n=420):
    s = html.unescape(re.sub(r"(?s)<[^>]+>", " ", str(s or "")))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:n]


def save(name, obj):
    json.dump(obj, open("data/off/%s.json" % name, "w"), ensure_ascii=False, separators=(",", ":"))


# Market summary and market capitalization by date (official, about a year)
mc = {r["businessDate"]: r for r in raw("marcap") if isinstance(r, dict) and r.get("businessDate")}
days = []
for r in raw("summary_hist"):
    if not isinstance(r, dict) or not r.get("businessDate"):
        continue
    m = mc.get(r["businessDate"], {})
    days.append([r["businessDate"], r.get("totalTurnover"), r.get("totalTradedShares"), r.get("totalTransactions"), r.get("tradedScrips"), m.get("marCap"), m.get("senMarCap"), m.get("floatMarCap"), m.get("senFloatMarCap")])
days.sort(key=lambda x: x[0], reverse=True)
save("market", {"cols": ["d", "turnover", "shares", "trades", "scrips", "mcap", "sen", "float", "senfloat"], "unit": "market cap values are in Rs million", "rows": days})

hol = []
for y in ("2026", "2027"):
    for r in raw("holidays_" + y):
        if isinstance(r, dict) and r.get("holidayDate"):
            hol.append([r["holidayDate"], r.get("holidayDescription") or ""])
save("holidays", sorted(set(map(tuple, hol))))

debt = {"debenture": [], "bond": []}
for r in raw("debenture"):
    debt["debenture"].append({"s": r.get("debentureSymbol") or r.get("searchName"), "n": r.get("debentureName"), "rate": r.get("couponRate"), "listed": r.get("listingDate"), "maturity": r.get("maturityDate"), "units": r.get("totalUnits")})
for r in raw("bond"):
    debt["bond"].append({"s": r.get("searchName"), "n": r.get("bondName"), "rate": r.get("couponRate"), "listed": r.get("listingDate"), "maturity": r.get("maturityDate"), "crore": r.get("amountInCrore"), "issued": r.get("issueDate")})
save("debt", debt)

save("margin", [{"s": r.get("symbol"), "n": r.get("securityName") or r.get("companyName"), "sec": r.get("sectorName"), "type": r.get("instrumentType"), "reg": r.get("regulatoryBody"), "web": r.get("website")} for r in raw("margin") if isinstance(r, dict)])

mem = []
for r in raw("brokers") + raw("dealers"):
    if not isinstance(r, dict):
        continue
    mem.append({"c": r.get("memberCode"), "n": r.get("memberName"), "t": (r.get("membershipTypeMaster") or {}).get("membershipType"), "ph": r.get("authorizedContactPersonNumber"), "who": r.get("authorizedContactPerson"),
                "on": r.get("activeStatus") == "A", "dealer": bool(r.get("isDealer")), "dist": sorted({x.get("districtName") for x in (r.get("districtList") or []) if x.get("districtName")})[:12]})
save("members", mem)

notices = []
for r in raw("notices"):
    if isinstance(r, dict):
        notices.append({"id": r.get("id"), "h": r.get("noticeHeading"), "b": txt(r.get("noticeBody"), 300), "exp": r.get("noticeExpiryDate"), "t": (r.get("noticeTypeId") or {}).get("noticeType"), "f": r.get("noticeFilePath")})
save("notices", notices)
press = []
pr = raw("press")
flat = []
for x in pr if isinstance(pr, list) else []:
    flat += x if isinstance(x, list) else [x]
for r in flat:
    if isinstance(r, dict):
        press.append({"h": r.get("noticeHeading"), "d": (r.get("approvedDate") or r.get("addedDate") or "")[:10], "f": r.get("noticeFilePath")})
save("press", press)
save("news", [{"t": txt(r.get("messageTitle"), 200), "d": (r.get("approvedDate") or r.get("addedDate") or r.get("expiryDate") or "")[:10], "b": txt(r.get("messageBody"), 360)} for r in raw("news")[:500] if isinstance(r, dict)])
# Company announcements: every one is classified by how much it can matter (3 can move the price, 2 is a date or a management change, 1 is routine), and kept by month
CLASSES = [
    (3, "Dividend", r"dividend|लाभांश"), (3, "Bonus or right share", r"bonus share|right share|rights? issue|बोनस|हकप्रद"), (3, "Merger", r"merger|acquisition|amalgamat|सम्मिलन|गाभ"),
    (3, "Suspension", r"suspen|\bhalt|delist|trading ban|निलम्बन"), (3, "Insider sale", r"intention (?:for|to) sell|sale of (?:promoter )?shares?|sell(?:ing)? shares"),
    (3, "Lock-in ends", r"lock[- ]?in"), (3, "Results", r"quarterly|financial (?:statement|result|highlight)|unaudited|audited|net profit|profit"), (3, "Issue or IPO", r"\bipo\b|\bfpo\b|issue (?:open|close|manager)|allotment|public issue|auction"),
    (3, "Penalty or case", r"penalt|fraud|fine\b|investigation|court|\bcase\b"),
    (2, "AGM or SGM", r"\bagm\b|\bsgm\b|general meeting|annual general"), (2, "Book close", r"book[- ]?clos"), (2, "Board decision", r"board (?:meeting|decision)|\bboard\b"),
    (2, "Management change", r"appointment|resign|\bceo\b|chief executive|chairman"), (2, "Credit rating", r"rating"),
]
CLS = [(k, t, re.compile(r, re.I)) for k, t, r in CLASSES]


def classify(title, body):
    text = (title or "") + " " + (body or "")[:300]
    best = (1, "Notice")
    for k, t, rx in CLS:
        if rx.search(text) and k > best[0]:
            best = (k, t)
    return best


cn = []
for r in raw("company_news"):
    if not isinstance(r, dict):
        continue
    t, b, d = txt(r.get("newsHeadline"), 200), txt(r.get("newsBody"), 360), (r.get("publishedDate") or "")[:10]
    k, tag = classify(t, b)
    cn.append([r.get("symbol") or "", d, t, b, k, tag, txt(r.get("securityName"), 80)])
cn.sort(key=lambda x: (x[1], x[0], x[2]), reverse=True)
os.makedirs("data/off/cn", exist_ok=True)
months = {}
for x in cn:
    months.setdefault(x[1][:7], []).append(x)
for m, rows in months.items():
    if len(m) == 7:
        p = "data/off/cn/%s.json" % m
        body = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        if not os.path.exists(p) or open(p).read() != body:
            open(p, "w").write(body)
open("data/off/cn/index.json", "w").write(json.dumps(sorted((m for m in months if len(m) == 7), reverse=True), separators=(",", ":")))
save("companynews", [{"s": x[0], "t": x[2], "d": x[1], "b": x[3], "n": x[6], "k": x[4], "g": x[5]} for x in cn[:1200]])
# what must not be missed: the last 45 days of announcements that can move a price (3) or set a date (2)
last = cn[0][1] if cn else ""
try:
    seen = {x["i"] for x in json.load(open("data/off/must.json"))["items"]}
    had = True
except Exception:
    seen, had = set(), False
import datetime as _dt
cut = (_dt.date.fromisoformat(last) - _dt.timedelta(days=45)).isoformat() if last else ""
mi = []
for x in cn:
    if x[4] >= 2 and x[1] >= cut:
        i = "%s|%s|%s" % (x[0], x[1], x[2][:50])
        mi.append({"i": i, "s": x[0], "d": x[1], "t": x[2], "b": x[3], "k": x[4], "g": x[5], "n": x[6], "new": had and i not in seen})
mi = mi[:500]
save("must", {"updated": last, "items": mi})
dis = raw("disclosure")
save("messages", [{"t": txt(r.get("messageTitle"), 200), "b": txt(r.get("messageBody"), 360), "d": r.get("expiryDate")} for r in (dis.get("exchangeMessages", []) if isinstance(dis, dict) else [])])

cls = {}
for r in raw("classification"):
    if isinstance(r, dict) and r.get("symbol"):
        cls[r["symbol"]] = {"isin": r.get("isin"), "listed": r.get("listingDate"), "fv": r.get("faceValue"), "type": (r.get("instrumentType") or {}).get("description"), "rating": r.get("creditRating"), "name": r.get("securityName") or r.get("issuerName"), "grp": (r.get("shareGroupId") or {}).get("name")}
save("classification", cls)
print("compact: %d days, %d debentures, %d bonds, %d margin, %d members, %d notices, %d news, %d company news, %d classified" % (len(days), len(debt["debenture"]), len(debt["bond"]), len(raw("margin")), len(mem), len(notices), len(raw("news")[:500]), len(raw("company_news")[:1200]), len(cls)))


# Volume profile of every stock from the saved daily prices: how much normally trades, how many days it traded, and whether it is thin (few shares, few days).
try:
    import gzip, glob, statistics
    SY = json.load(open("data/derived/symbols.json"))
    series = {}
    for p in glob.glob("data/prices/*.json.gz"):
        sy = os.path.basename(p)[:-8]
        if sy not in SY:
            continue
        try:
            d = json.load(gzip.open(p, "rt"))
        except Exception:
            continue
        ci = {c: i for i, c in enumerate(d["cols"])}
        if "qty" not in ci:
            continue
        series[sy] = [(r[ci["d"]], float(r[ci["qty"]] or 0), float(r[ci["amt"]] or 0), float(r[ci["c"]] or 0)) for r in d["rows"][-90:]]
    days = sorted({x[0] for v in series.values() for x in v})[-60:]
    dset, vol = set(days), {}
    for sy, rows in series.items():
        by = {x[0]: x for x in rows if x[0] in dset}
        q = [by[d][1] if d in by else 0.0 for d in days]
        a = [by[d][2] if d in by else 0.0 for d in days]
        if not any(q):
            continue
        q20, a20 = q[-20:], a[-20:]
        vol[sy] = {"s": SY[sy].get("s", ""), "n": SY[sy].get("n", ""), "c": (rows[-1][3] if rows else 0), "q20": round(sum(q20) / 20), "q60": round(sum(q) / len(q)), "a20": round(sum(a20) / 20), "med": round(statistics.median(q)),
                   "dt": sum(1 for x in q if x > 0), "dt20": sum(1 for x in q20 if x > 0), "last": q[-1], "mx": max(q), "d": days[-1]}
    save("volume", {"updated": days[-1] if days else "", "days": len(days), "rows": vol})
    print("volume: %d stocks" % len(vol))
except Exception as e:
    print("volume FAILED", repr(e)[:120])
