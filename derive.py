"""Builds the 'NEPSE data' views from the price archive already in this repository (no network, no database):
data/day/YYYY-MM.json.gz   every stock, every trading day, month by month (stock trading by date, market cap by date, sector summary by date)
data/derived/navg.json     N-day average price (volume weighted) for every stock
data/derived/periods.json  weekly and monthly reports: index, turnover, shares, best and weakest stocks
data/derived/symbols.json  name and sector of every stock
Run after the close: python derive.py"""
import gzip, json, os, datetime as dt
from collections import defaultdict

import io


def write_gz(path, obj):
    """Same bytes for the same content (no timestamp), and nothing is rewritten when it did not change, so the repository only grows by what is new."""
    raw = json.dumps(obj, separators=(",", ":")).encode()
    if b"Infinity" in raw or b"NaN" in raw:   # not valid JSON: the browser would reject the whole file
        import re
        raw = re.sub(rb'(?<![\w"])-?(?:Infinity|NaN)(?![\w"])', b"0", raw)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as g:
        g.write(raw)
    data = buf.getvalue()
    try:
        if open(path, "rb").read() == data:
            return
    except Exception:
        pass
    open(path, "wb").write(data)


os.makedirs("data/day", exist_ok=True)
os.makedirs("data/derived", exist_ok=True)
by_month, series = defaultdict(list), {}
for f in sorted(os.listdir("data/prices")):
    if not f.endswith(".json.gz"):
        continue
    try:
        d = json.load(gzip.open("data/prices/" + f))
    except Exception:
        continue
    s = d.get("s") or f[:-8]
    series[s] = d.get("rows") or []
# Days newer than the archive (added daily by `feed.py daypatch` into data/day) are laid over it
patched = []
for f in sorted(os.listdir("data/day")):
    if f.endswith(".json.gz") and len(f) == 15:
        try:
            patched += json.load(gzip.open("data/day/" + f, "rt")).get("rows", [])
        except Exception:
            pass
patched.sort(key=lambda r: (r[0], r[1]))
for r in patched:
    cur = series.setdefault(r[1], [])
    if not cur or r[0] > cur[-1][0]:
        cur.append([r[0], r[2], r[3], r[4], r[5], r[6], r[7], r[8]])
for s, rows in series.items():
    for r in rows:
        if len(r) >= 8 and r[0]:
            by_month[r[0][:7]].append([r[0], s, r[1], r[2], r[3], r[4], r[5], r[6], r[7]])
for m, rows in by_month.items():
    rows.sort(key=lambda x: (x[0], x[1]))
    write_gz("data/day/%s.json.gz" % m, {"cols": ["d", "s", "o", "h", "l", "c", "chg", "qty", "amt"], "rows": rows})
months = sorted(by_month)
last = max((r[-1][0] for r in series.values() if r), default="")
json.dump({"months": months, "last": last, "updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, open("data/day/index.json", "w"))

# N-day volume weighted average price: total turnover divided by total shares over the last N trading days of that stock.
WIN = [5, 10, 20, 30, 60, 90, 180, 365]
navg = {}
for s, rows in series.items():
    rows = [r for r in rows if r[0]]
    if not rows:
        continue
    rows.sort(key=lambda r: r[0])
    o = {"last": rows[-1][4], "d": rows[-1][0]}
    for n in WIN:
        seg = rows[-n:]
        q = sum(r[6] or 0 for r in seg)
        a = sum(r[7] or 0 for r in seg)
        if q > 0 and len(seg) >= min(n, 3):
            o["w%d" % n] = round(a / q, 2)
    navg[s] = o
json.dump({"d": last, "windows": WIN, "rows": navg}, open("data/derived/navg.json", "w"), separators=(",", ":"))

# Name and sector of every stock, from the latest saved Today page
sym = {}
try:
    t = json.load(open("data/snap/today.json"))
    for r in t.get("rows", []):
        sym[r["symbol"]] = {"n": r.get("name", ""), "s": r.get("sector", "")}
except Exception:
    pass
try:
    for r in json.load(open("data/snap/heatmap.json")).get("rows", []):
        sym.setdefault(r["symbol"], {"n": "", "s": r.get("sector", "")})
except Exception:
    pass
json.dump(sym, open("data/derived/symbols.json", "w"), separators=(",", ":"))

# Weekly and monthly reports
idx = []
try:
    idx = json.load(gzip.open("data/index/NEPSE.json.gz")).get("rows", [])
except Exception:
    pass
ix = {r[0]: r for r in idx}
day = defaultdict(lambda: [0, 0, 0])  # amt, qty, stocks
per = {"week": defaultdict(list), "month": defaultdict(list)}
for m, rows in by_month.items():
    for r in rows:
        x = day[r[0]]; x[0] += r[8] or 0; x[1] += r[7] or 0; x[2] += 1
stk = defaultdict(lambda: defaultdict(list))
for s, rows in series.items():
    for r in rows:
        if r[0]:
            stk[s][r[0]] = r


def wk(d):
    x = dt.date.fromisoformat(d)
    return (x - dt.timedelta(days=x.weekday())).isoformat()


for d in sorted(day):
    per["week"][wk(d)].append(d)
    per["month"][d[:7]].append(d)


# Best and weakest stocks of a period: company shares only (not debentures, funds or promoter shares), adjusted for bonus and right shares,
# and only stocks that really traded in the period (at least Rs 5 lakh in all), so a thin bond or a bonus date never tops the list.
try:
    ADJ = json.load(gzip.open("data/adj/all.json.gz")).get("rows", {})
except Exception:
    ADJ = {}
try:
    TYPES = {k: v.get("ty") for k, v in json.load(open("data/derived/stocktable.json")).get("rows", {}).items()}
except Exception:
    TYPES = {}


def adj_factor(s, d0, d1):
    f = 1.0
    for e in ADJ.get(s, []):
        if d0 < str(e[0]) <= d1:
            f *= float(e[1]) or 1.0
    return f


def build(kind, keep):
    out = []
    for key in sorted(per[kind])[-keep:]:
        ds = per[kind][key]
        first, lastd = ds[0], ds[-1]
        a = ix.get(first); b = ix.get(lastd)
        hi = max((ix[d][2] for d in ds if d in ix), default=None)
        lo = min((ix[d][3] for d in ds if d in ix), default=None)
        o = {"k": key, "from": first, "to": lastd, "days": len(ds), "amt": sum(day[d][0] for d in ds), "qty": sum(day[d][1] for d in ds)}
        if a and b:
            o.update({"open": a[1], "close": b[4], "hi": hi, "lo": lo})
        mv = []
        for s, dd in stk.items():
            rs = [dd[d] for d in ds if d in dd]
            if len(rs) >= 2 and rs[0][4]:
                if TYPES and TYPES.get(s) not in (None, "Company share"):
                    continue
                f = adj_factor(s, ds[0], ds[-1])
                mv.append((s, round((rs[-1][4] / (rs[0][4] * f) - 1) * 100, 2), sum(r[7] or 0 for r in rs)))
        mv = [m for m in mv if m[2] >= 5e5]
        mv.sort(key=lambda m: -m[1])
        o["up"] = [[s, c] for s, c, _ in mv[:3]]
        o["down"] = [[s, c] for s, c, _ in mv[-3:][::-1]]
        out.append(o)
    return out


json.dump({"d": last, "weeks": build("week", 156), "months": build("month", 400)}, open("data/derived/periods.json", "w"), separators=(",", ":"))
print("derive: %d months, %d stocks, last %s" % (len(months), len(series), last))
