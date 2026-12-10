"""A plain list of what Sanket holds: each record set, what it covers, how far it reaches and how fresh it is.
The Ask page reads it to check, before it answers, that the records a question needs exist and are up to date, and to say so plainly when they do not.
Written to data/catalog.json. No database; it only reads files already in this repository."""
import gzip, json, os, glob, time

D = "data/"
today = time.strftime("%Y-%m-%d")


def rd(p):
    try:
        return json.load(gzip.open(D + p, "rt")) if p.endswith(".gz") else json.load(open(D + p))
    except Exception:
        return None


def days_old(d):
    try:
        return (time.mktime(time.strptime(today, "%Y-%m-%d")) - time.mktime(time.strptime(str(d)[:10], "%Y-%m-%d"))) // 86400
    except Exception:
        return None


S = []


def add(key, title, covers, first, last, n, unit, topics, stale_after=5):
    age = days_old(last) if last else None
    S.append({"key": key, "title": title, "covers": covers, "from": first, "to": last, "n": n, "unit": unit, "topics": topics, "age": age, "fresh": age is None or age <= stale_after})


f = rd("floor/index.json")
if f and f.get("days"):
    add("floor", "Floorsheet (every trade, with buyer and seller broker)", "all NEPSE trades of each day", f["days"][0], f["days"][-1], len(f["days"]), "trading days", ["floorsheet", "trade", "broker", "buyer", "seller", "biggest trade"])
d = rd("day/index.json")
if d:
    add("day", "Daily market files (every stock, every day)", "open, high, low, close, volume, turnover, trades", "1995-07" if not d.get("months") else d["months"][0], d.get("last"), len(d.get("months", [])), "months", ["price", "history", "volume", "turnover", "gainers", "losers", "market"])
e = rd("events/index.json")
if e:
    add("events", "Company and exchange notices (ShareSansar)", "AGM, dividend, book close, listing, right and bonus notices", (e.get("years") or ["?"])[0], (e.get("updated") or "")[:10], None, "years " + str(len(e.get("years", []))), ["notice", "news", "announcement", "agm", "book close", "lock-in"], 3)
b = rd("broker/index.json")
if b:
    add("broker", "Broker buy and sell totals by day", "each broker's bought and sold amount", b.get("from"), b.get("upto"), len(b.get("brokers", [])), "brokers", ["broker", "bought", "sold", "net buying"])
m = rd("margin/index.json")
if m and m.get("days"):
    ks = sorted(m["days"]); add("margin", "Margin lending", "margin loan count, quantity and amount", ks[0], ks[-1], len(ks), "days", ["margin"], 5)
sh = rd("shares.json.gz")
if sh:
    add("shares", "Share counts (listed, promoter, public)", "shares each company has issued and who holds them", None, sh.get("updated"), len(sh.get("rows", {})), "companies", ["promoter", "public", "shares", "ownership", "holding"], 14)
fl = rd("fund/latest.json.gz")
if fl:
    add("fund", "Company figures (EPS, P/E, book value, profit)", "latest report of each company", None, fl.get("updated"), len(fl.get("rows", {})), "companies", ["eps", "pe", "book value", "profit", "roe", "fundamental"], 7)
qs = glob.glob(D + "fund/q/*.json.gz")
if qs:
    last = ""
    for p in qs[:400]:
        r = json.load(gzip.open(p, "rt"))["rows"]
        if r:
            last = max(last, "%s-%s" % (r[-1]["fy"], r[-1]["q"]))
    add("quarterly", "Quarterly reports", "profit and EPS of each quarter", None, "latest report " + last, len(qs), "companies", ["quarter", "quarterly", "q1", "q2", "q3", "q4"], 400)
q = rd("fund/quality.json")
if q:
    add("quality", "Quarterly data check", "each quarter tested and compared with the company's own notice", None, q.get("updated"), q.get("stats", {}).get("rows"), "quarters", ["verified", "check"], 3)
dv = rd("div/all.json.gz")
if dv:
    add("div", "Dividends and right shares", "cash, bonus and right per company and year", None, (dv.get("meta") or {}).get("updated"), (dv.get("meta") or {}).get("records"), "records", ["dividend", "bonus", "right share"], 7)
mf = rd("mf/nav.json.gz")
if mf and mf.get("rows"):
    ds = [x.get("d") for x in mf["rows"] if x.get("d")]
    add("mf", "Mutual fund NAV", "net asset value of each fund", min(ds), max(ds), len(set(x.get("s") for x in mf["rows"])), "funds", ["nav", "mutual fund"], 10)
st = rd("derived/stocktable.json")
if st:
    add("stocktable", "Stock table (price, change, P/E, volume, ownership per stock)", "one row per listed stock", None, st.get("d"), len(st.get("rows", {})), "stocks", ["screen", "price", "sector"], 4)
pr = rd("policy/index.json")
if pr:
    add("policy", "Policy and rates (NRB, SEBON, NEPSE rules)", "policy rates, margin rules, circuit limits", None, (pr.get("updated") or "")[:10], len(pr.get("sources", [])), "sources", ["policy", "interest rate", "nrb", "sebon", "rule"], 10)
po = rd("preopen/latest.json")
if po:
    add("preopen", "Pre-open session", "pre-open orders and indicative prices", po.get("day"), po.get("day"), None, "latest day", ["pre-open", "pre open"], 3)
bs = rd("derived/basestudy.json")
if bs:
    add("basestudy", "Study of past cases (what usually followed lock-in endings, 52-week highs, oversold prices)", "median changes over the next 20 and 60 trading days", None, bs.get("updated"), (bs.get("lockin") or {}).get("notices"), "lock-in cases", ["usually happens", "historically", "lock-in", "52 week high", "oversold"], 14)
ex = {"updated": today, "sets": S}
json.dump(ex, open(D + "catalog.json", "w"), separators=(",", ":"))
for x in S:
    print("%-10s %-14s to %-22s age %-5s %s" % (x["key"], x["from"] or "-", x["to"], x["age"], "ok" if x["fresh"] else "STALE"))
