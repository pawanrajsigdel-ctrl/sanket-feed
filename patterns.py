"""Monthly price record of every company share, for the Pattern finder page. Built from the price archive in this repository. No network, no database.
data/derived/patterns.json.gz  {"d": last day, "idx": {"s": first month, "c": [NEPSE month-end close...]},
  "rows": {SYMBOL: {"n": name, "g": sector, "s": first month "YYYY-MM", "lo": [lowest traded low of each month], "hi": [highest traded high], "al": [lowest low adjusted for bonus and right shares], "ah": [highest high adjusted], "c": [month-end close adjusted], "t": [month-end close as traded]}}}
A month with no trading holds 0. Run after adj.py: python patterns.py"""
import gzip, json, os


def load(p):
    try:
        return json.load(gzip.open(p))
    except Exception:
        return {}


def ym_index(ym):
    return int(ym[:4]) * 12 + int(ym[5:7]) - 1


def ym_text(i):
    return "%04d-%02d" % (i // 12, i % 12 + 1)


try:
    sym = json.load(open("data/derived/symbols.json"))
except Exception:
    sym = {}
adj = (load("data/adj/all.json.gz").get("rows") or {})
out, last_all, first_all = {}, "", 9999 * 12
for s, info in sorted(sym.items()):
    d = load("data/prices/%s.json.gz" % s)
    rows = d.get("rows") or []
    if len(rows) < 60:
        continue
    ev = adj.get(s) or []
    fct = 1.0
    for e in ev:
        fct *= e[1]
    k = 0
    m = {}  # month index -> [lo, hi, al, ah, close adj, close traded]
    for r in rows:
        while k < len(ev) and ev[k][0] <= r[0]:
            fct /= ev[k][1]
            k += 1
        hi, lo, cl = r[2] or r[4], r[3] or r[4], r[4]
        if not cl or cl <= 0:
            continue
        hi, lo = max(hi, cl), min(lo, cl) if lo else cl
        i = ym_index(r[0][:7])
        a = m.get(i)
        if a is None:
            m[i] = [lo, hi, lo * fct, hi * fct, cl * fct, cl]
        else:
            a[0], a[1] = min(a[0], lo), max(a[1], hi)
            a[2], a[3] = min(a[2], lo * fct), max(a[3], hi * fct)
            a[4], a[5] = cl * fct, cl
    if len(m) < 12:
        continue
    lo_i, hi_i = min(m), max(m)
    cols = [[], [], [], [], [], []]
    for i in range(lo_i, hi_i + 1):
        a = m.get(i)
        for c in range(6):
            cols[c].append(round(a[c], 2) if a else 0)
    last_all = max(last_all, rows[-1][0])
    first_all = min(first_all, lo_i)
    out[s] = {"n": info.get("n", s), "g": info.get("s", ""), "s": ym_text(lo_i), "lo": cols[0], "hi": cols[1], "al": cols[2], "ah": cols[3], "c": cols[4], "t": cols[5]}
ix = load("data/index/NEPSE.json.gz").get("rows") or []
mm = {}
for r in ix:
    i = ym_index(r[0][:7])
    if i >= first_all:
        mm[i] = r[4]
idx = {"s": ym_text(min(mm)), "c": [round(mm.get(i, 0), 2) for i in range(min(mm), max(mm) + 1)]} if mm else {"s": "", "c": []}
os.makedirs("data/derived", exist_ok=True)
with gzip.open("data/derived/patterns.json.gz", "wt", compresslevel=9) as f:
    json.dump({"d": last_all, "idx": idx, "rows": out}, f, separators=(",", ":"))
print("patterns: %d stocks, last %s, %d bytes" % (len(out), last_all, os.path.getsize("data/derived/patterns.json.gz")))
