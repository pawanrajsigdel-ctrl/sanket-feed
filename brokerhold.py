"""All-time broker position by stock, built from the permanent trade record in data/pos (every day since 2015).
 data/derived/brokerhold.json.gz = {"updated": day, "from": first day, "brokers": {id: {"bq": shares bought, "sq": shares sold, "st": [[SYMBOL, bought, sold], ...] (up to 150 stocks, most traded first)}}}
Net (bought minus sold) is what the broker has added to its own and clients' books on the exchange. It is not a demat holding: bonus shares, IPO allotment, off-market transfers and mergers are not trades."""
import glob, gzip, json, os, collections
tot = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0])); first = "9999"; last = ""
for f in glob.glob("data/pos/*/*.json.gz"):
    s = os.path.basename(f)[:-8]
    try: rows = json.load(gzip.open(f))["rows"]
    except Exception: continue
    for d, b, bq, sq in rows:
        t = tot[b][s]; t[0] += bq; t[1] += sq
        if d < first: first = d
        if d > last: last = d
out = {"updated": last, "from": first, "brokers": {}}
for b, m in tot.items():
    st = sorted(([s, v[0], v[1]] for s, v in m.items()), key=lambda r: -(r[1] + r[2]))[:150]
    out["brokers"][str(b)] = {"bq": sum(v[0] for v in m.values()), "sq": sum(v[1] for v in m.values()), "st": st}
os.makedirs("data/derived", exist_ok=True)
with gzip.open("data/derived/brokerhold.json.gz", "wt") as g: json.dump(out, g, separators=(",", ":"))
print("brokers", len(out["brokers"]), "from", first, "to", last)
