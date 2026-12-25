"""Fills ONE missing floorsheet day from merolagani.com's date-filtered floorsheet (NEPSE serves only the current day).
Usage: python floorml.py 2026-12-21 [probe]
The day is saved only when, for at least 97% of the stocks traded that day, the shares add up to the price file's volume (within 1%). Otherwise nothing is saved."""
import sys, os, json, gzip, glob, time, collections
import merolagani as M
day = sys.argv[1]; probe = "probe" in sys.argv[2:]
qty = {}
for p in sorted(glob.glob("data/day/*.json.gz")):
    for r in json.load(gzip.open(p, "rt"))["rows"]:
        if r[0] == day: qty[r[1]] = float(r[7] or 0)
print("price file has", len(qty), "stocks for", day, flush=True)
if not qty: sys.exit("no price data for that day, nothing to check against")
t0 = time.time()
tr, pages, total = M.fetch(day, pause=1.0, max_pages=6000, limit=3 if probe else None)
print("trades", len(tr), "pages read", pages, "total pages claimed", total, "%.0fs" % (time.time() - t0), flush=True)
if probe: sys.exit(0)
aq = collections.defaultdict(float)
for x in tr: aq[x[0]] += x[3]
k = [s for s, v in qty.items() if v]; ok = [s for s in k if abs(aq.get(s, 0) / qty[s] - 1) < 0.01]
print("stocks matching price file: %d of %d" % (len(ok), len(k)), flush=True)
bad = [(s, aq.get(s, 0), qty[s]) for s in k if s not in ok][:15]; print("not matching (sample):", bad, flush=True)
if len(ok) < 0.97 * len(k) or len(tr) < 5000: sys.exit("totals do not match the price file: nothing saved")
rows = [[x[0], x[1], x[2], x[3], round(x[4] / x[3], 2) if x[3] else 0.0, x[4], "", x[5]] for x in tr]
os.makedirs("data/floor", exist_ok=True)
body = json.dumps({"d": day, "cols": ["symbol", "buyer", "seller", "qty", "rate", "amount", "time", "id"], "rows": rows}, separators=(",", ":"))
with gzip.open("data/floor/%s.json.gz" % day, "wt", encoding="utf-8", compresslevel=9) as f: f.write(body)
days = sorted(x[:-8] for x in os.listdir("data/floor") if x.endswith(".json.gz") and len(x) == 18)
import datetime as dt
json.dump({"days": days, "updated": dt.datetime.utcnow().isoformat() + "Z"}, open("data/floor/index.json", "w"))
print("saved", len(rows), "trades;", len(days), "days in the archive")
