# Quarterly reports of every company (EPS, net profit, net worth, ROE, assets, deposits) from the open dataset, written as small static files. No database writes.
import csv, io, gzip, json, os, collections, requests
U = "https://raw.githubusercontent.com/menaceXnadin/nepse-historical-market-data-csv/master/data/quarterly_reports.csv"
r = requests.get(U, timeout=120); r.raise_for_status()
rows = list(csv.DictReader(io.StringIO(r.text)))
print("columns:", list(rows[0].keys()), "rows:", len(rows))
def num(v):
    try: return round(float(str(v).replace(",", "")), 2)
    except Exception: return None
by = collections.defaultdict(list)
for t in rows:
    q = str(t.get("quarter", "")).lower().replace("q", "")
    if not t.get("symbol") or not q.isdigit(): continue
    by[t["symbol"].strip().upper()].append({"fy": t["fiscal_year"], "q": int(q), "eps": num(t.get("eps")), "np": num(t.get("net_profit")), "nw": num(t.get("net_worth")), "roe": num(t.get("roe")), "roa": num(t.get("roa")), "paid": num(t.get("paidup_capital")), "assets": num(t.get("total_assets")), "dep": num(t.get("deposit")), "dps": num(t.get("dps")), "inv": num(t.get("investments")), "oi": num(t.get("operating_income")), "ox": num(t.get("operating_expenses")), "res": num(t.get("reserve_surplus")), "gr": num(t.get("growth_rate"))})
os.makedirs("data/fund/q", exist_ok=True)
for s, v in by.items():
    v.sort(key=lambda x: (x["fy"], x["q"]))
    json.dump({"s": s, "rows": v}, gzip.open("data/fund/q/%s.json.gz" % s, "wt"), separators=(",", ":"))
fys = collections.Counter(x["fy"] for v in by.values() for x in v)
print("companies:", len(by), "fiscal years:", sorted(fys.items()))

dp = [(x["fy"], x["q"], x["dps"]) for v in by.values() for x in v if x.get("dps")]
print("rows with a dividend figure:", len(dp), "e.g.", dp[:5])
