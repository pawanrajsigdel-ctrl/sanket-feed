"""Checks the saved data against itself and writes data/off/audit.json: missing days, impossible prices, duplicates, and floor-sheet totals that do not match the day's price totals."""
import json, gzip, glob, os, collections, datetime as dt
D = "data"
def gz(p): return json.load(gzip.open(p, "rt"))
out = {"checked": dt.date.today().isoformat(), "issues": [], "stats": {}}
def issue(kind, detail, n=1): out["issues"].append({"k": kind, "n": n, "t": detail})

# 1. day files: stocks per day, against the index's trading days
idx = gz(f"{D}/index/NEPSE.json.gz")["rows"]
idays = [r[0] for r in idx if r[0] >= "2015-01-01"]
perday = collections.defaultdict(lambda: [0, 0.0, 0.0])
dupes = 0
for p in sorted(glob.glob(f"{D}/day/*.json.gz")):
    j = gz(p); seen = set()
    for r in j["rows"]:
        k = (r[0], r[1])
        if k in seen: dupes += 1
        seen.add(k)
        a = perday[r[0]]; a[0] += 1; a[1] += float(r[7] or 0); a[2] += float(r[8] or 0)
out["stats"]["day_files_days"] = len(perday)
if dupes: issue("duplicate rows in day files", f"{dupes} repeated stock-day rows")
miss = [d for d in idays if d >= "2020-01-01" and d not in perday and idx and any(r[0] == d and (r[5] or 0) > 0 for r in idx)]
if miss: issue("trading days missing from day files", f"{len(miss)} days with index volume but no stock rows, e.g. {miss[:6]}", len(miss))
thin = sorted([(d, v[0]) for d, v in perday.items() if d >= "2020-01-01" and v[0] < 100])
if thin: issue("days with very few stocks", f"{len(thin)} days under 100 stocks, e.g. {thin[:6]}", len(thin))

# 2. per-stock price files
bad = collections.Counter(); ex = collections.defaultdict(list)
for p in glob.glob(f"{D}/prices/*.json.gz"):
    s = os.path.basename(p)[:-8]; rows = gz(p)["rows"]; prev = None; ds = set()
    for r in rows:
        d, o, h, l, c = r[0], r[1], r[2], r[3], r[4]
        if d in ds: bad["dup"] += 1; ex["dup"].append(f"{s} {d}")
        ds.add(d)
        if prev and d <= prev: bad["order"] += 1; ex["order"].append(f"{s} {d}")
        prev = d
        if not c or c <= 0: bad["zero"] += 1; ex["zero"].append(f"{s} {d}"); continue
        if h and l and (h < l - 1e-6 or c > h * 1.001 or c < l * 0.999): bad["range"] += 1; ex["range"].append(f"{s} {d} l{l} c{c} h{h}")
        chg = r[5]
        if chg is not None and abs(chg) > 60 and d >= "2018-01-01": bad["jump"] += 1; ex["jump"].append(f"{s} {d} {chg}%")
names = {"dup": "duplicate stock-day rows", "order": "dates out of order", "zero": "zero or missing close", "range": "close outside the day's low-high", "jump": "daily move above 60%"}
for k, n in bad.items(): issue(names[k], f"{n} rows, e.g. {ex[k][:5]}", n)

# 3. floor sheet against the price files (equities and funds that have a price file), shares and amount per day
pday = collections.defaultdict(float); have = set()
for p in glob.glob(f"{D}/prices/*.json.gz"):
    j = gz(p); have.add(j["s"])
    for r in j["rows"]:
        if r[0] >= "2026-07-01": pday[r[0]] += float(r[7] or 0)
fl = []
for p in sorted(glob.glob(f"{D}/floor/2*.json.gz")):
    j = gz(p); d = j["d"]; a = sum(r[5] for r in j["rows"] if r[0] in have)
    if not pday.get(d): issue("floor day without price totals", d); continue
    ra = a / pday[d]; fl.append((d, len(j["rows"]), round(ra, 4)))
    if abs(ra - 1) > 0.02: issue("floor sheet total differs from price total", f"{d}: floor Rs {a:,.0f} vs prices Rs {pday[d]:,.0f} (ratio {ra:.3f})")
out["stats"]["floor_days_compared"] = len(fl)
out["stats"]["floor_ratio_range"] = [min(x[2] for x in fl), max(x[2] for x in fl)] if fl else None

# 4. broker files: last date and gaps
for p in glob.glob(f"{D}/broker/*.json.gz"):
    j = gz(p); ds = [r[0] for r in j["rows"]]
    if ds and ds[-1] < max(perday): issue("broker file behind the market", f"broker {j['b']} ends {ds[-1]}")
out["stats"]["last_market_day"] = max(perday)
out["stats"]["broker_files"] = len(glob.glob(f"{D}/broker/*.json.gz"))
os.makedirs(f"{D}/off", exist_ok=True)
json.dump(out, open(f"{D}/off/audit.json", "w"), indent=1)
print(json.dumps(out, indent=1)[:6000])
