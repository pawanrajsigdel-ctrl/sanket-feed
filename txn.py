"""Number of transactions (floor-sheet rows) per day, and per stock for the latest day. Matches the exchange's own 'Transaction' count.
 data/derived/txn.json = {"updated": day, "days": {day: total}, "last": {"d": day, "by": {SYMBOL: count}}}"""
import glob, gzip, json, os, collections
days = {}; last = None
for f in sorted(glob.glob("data/floor/*.json.gz")):
    try: d = json.load(gzip.open(f))
    except Exception: continue
    days[d["d"]] = len(d["rows"]); last = d
by = collections.Counter(r[0] for r in last["rows"]) if last else {}
out = {"updated": last["d"] if last else "", "days": days, "last": {"d": last["d"] if last else "", "by": dict(by)}}
os.makedirs("data/derived", exist_ok=True)
json.dump(out, open("data/derived/txn.json", "w"), separators=(",", ":"))
print("txn days", len(days), "last", out["updated"], sum(by.values()))
