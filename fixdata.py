"""Repairs the saved price archive and reports what it changed (data/off/fixlog.json):
 1. removes exact duplicate stock-day rows (day files and price files) and sorts by date
 2. drops rows with no close; widens a day's high/low when the open or close lies outside them
 3. fills stock-days that traded on the floor but are missing from the price files, using the floor sheet (open = first trade, close = last trade)
Safe to run again: it only adds rows that are missing."""
import json, gzip, glob, os, collections
D = "data"
def gz(p): return json.load(gzip.open(p, "rt"))
def wr(p, o):
    with gzip.open(p, "wt", encoding="utf-8", compresslevel=9) as f: json.dump(o, f, separators=(",", ":"))
FILLED = []
log = collections.Counter(); sample = collections.defaultdict(list)
def note(k, s):
    log[k] += 1
    if len(sample[k]) < 5: sample[k].append(s)

SYM = json.load(open(f"{D}/derived/symbols.json"))
# floor days -> per symbol OHLC
floor = {}
for p in sorted(glob.glob(f"{D}/floor/2*.json.gz")):
    j = gz(p); d = j["d"]; by = collections.defaultdict(list)
    for r in j["rows"]: by[r[0]].append(r)
    agg = {}
    for s, rs in by.items():
        rs.sort(key=lambda r: str(r[7]))          # contract numbers run in trade order
        rates = [r[4] for r in rs if r[4] and r[4] > 0]
        if not rates: continue
        agg[s] = [d, rs[0][4], max(rates), min(rates), rs[-1][4], None, int(sum(r[3] for r in rs)), round(sum(r[5] for r in rs))]
    floor[d] = agg

# prices files
files = {os.path.basename(p)[:-8]: p for p in glob.glob(f"{D}/prices/*.json.gz")}
for s in {s for a in floor.values() for s in a}:
    if s not in files and s in SYM: files[s] = f"{D}/prices/{s}.json.gz"
for s, p in files.items():
    if os.path.exists(p): j = gz(p)
    else: j = {"s": s, "cols": ["qty", "amt"], "rows": []}
    rows, seen, out = j["rows"], set(), []
    for r in rows:
        if r[0] in seen: note("duplicate price rows removed", f"{s} {r[0]}"); continue
        seen.add(r[0])
        if not r[4] or r[4] <= 0: note("rows with no close removed", f"{s} {r[0]}"); continue
        o, h, l, c = r[1], r[2], r[3], r[4]
        nh = max(x for x in (o, h, c) if x); nl = min(x for x in (o, l, c) if x)
        if (nh != h or nl != l) and abs(nh - h) + abs(nl - l) > 1e-6: note("high/low widened to include open and close", f"{s} {r[0]}"); r = [r[0], o, nh, nl, c] + list(r[5:])
        out.append(list(r))
    out.sort(key=lambda r: r[0])
    # fill from floor
    have = {r[0] for r in out}; added = 0
    for d, agg in floor.items():
        if s in agg and d not in have:
            out.append(list(agg[s])); added += 1; FILLED.append((d, s, list(agg[s])));  note("stock-days filled from the floor sheet", f"{s} {d}")
    if added:
        out.sort(key=lambda r: r[0]); prev = None
        for r in out:                                  # change % against the previous close, only for the rows we built
            if r[5] is None: r[5] = round((r[4] / prev - 1) * 100, 2) if prev else 0.0
            prev = r[4]
        for f in FILLED:
            if f[1] == s and f[2][5] is None: f[2][5] = next((x[5] for x in out if x[0] == f[0]), 0.0)
    if out != rows or not os.path.exists(p):
        j["rows"] = out; wr(p, j)

# day files
for p in sorted(glob.glob(f"{D}/day/2*.json.gz")):
    j = gz(p); seen = {}; 
    for r in j["rows"]: seen[(r[0], r[1])] = r
    if len(seen) != len(j["rows"]):
        note("duplicate day-file rows removed", os.path.basename(p)); log["duplicate day-file rows removed"] += len(j["rows"]) - len(seen) - 1
        j["rows"] = sorted(seen.values(), key=lambda r: (r[0], r[1])); wr(p, j)
# day files: add every floor-day stock-day that the price files have and the day files lack (also whole days, such as a day the daily job missed)
FD = set(floor)
P = collections.defaultdict(list)
for s in files:
    if os.path.exists(files[s]):
        for r in gz(files[s])["rows"]:
            if r[0] in FD and s in floor[r[0]]: P[r[0][:7]].append([r[0], s, r[1], r[2], r[3], r[4], r[5], r[6], r[7]])
for m, add in P.items():
    p = f"{D}/day/{m}.json.gz"
    j = gz(p) if os.path.exists(p) else {"cols": ["d", "s", "o", "h", "l", "c", "chg", "qty", "amt"], "rows": []}
    have = {(r[0], r[1]) for r in j["rows"]}; n = [a for a in add if (a[0], a[1]) not in have]
    if n:
        j["rows"] = sorted(j["rows"] + n, key=lambda r: (r[0], r[1])); wr(p, j); log["stock-days added to the day files"] += len(n)
os.makedirs(f"{D}/off", exist_ok=True)
json.dump({"counts": log, "samples": sample}, open(f"{D}/off/fixlog.json", "w"), indent=1)
print(json.dumps({"counts": log, "samples": sample}, indent=1)[:3000])
