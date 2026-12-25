"""Audit of the permanent broker record against the daily price files, for every stock and every day.
A trading day is complete when the shares bought by all brokers (data/pos) equal the day's volume in the price file (data/prices) and bought equals sold.
Writes data/derived/posaudit.json: per day the stocks that are missing or differ, per stock the counts. Reads only files in this repository."""
import gzip, json, os, collections, time

D = "data/"
def rd(p):
    try: return json.load(gzip.open(D + p, "rt"))
    except Exception: return None

st = json.load(open(D + "derived/stocktable.json"))["rows"]
syms = sorted(st)
missing_by_day = collections.defaultdict(list)   # day -> stocks with volume but no broker rows
diff_by_day = collections.defaultdict(list)      # day -> stocks whose broker total differs from volume
imb = []                                         # stock, day: bought != sold
per = {}
checked = 0; ok = 0
for s in syms:
    pr = rd("prices/%s.json.gz" % s)
    if not pr or not pr.get("rows"): continue
    vol = {r[0]: float(r[6] or 0) for r in pr["rows"] if float(r[6] or 0) > 0 and r[0] >= "2015-01-01"}
    if not vol: continue
    b = collections.Counter(); k = collections.Counter(); has = set()
    for y in range(int(min(vol)[:4]), int(time.strftime("%Y")) + 1):
        po = rd("pos/%d/%s.json.gz" % (y, s))
        if not po: continue
        for d, br, bq, sq in po["rows"]:
            b[d] += bq; k[d] += sq; has.add(d)
    m = d_ = 0
    for d, v in vol.items():
        checked += 1
        if d not in has: missing_by_day[d].append(s); m += 1
        elif abs(b[d] - v) > 1: diff_by_day[d].append(s); d_ += 1
        else:
            ok += 1
            if abs(b[d] - k[d]) > 1: imb.append([s, d])
    per[s] = [len(vol), m, d_]
out = {"updated": time.strftime("%Y-%m-%d"), "checked": checked, "complete": ok, "missing": sum(len(v) for d, v in missing_by_day.items() if d >= "2015-01-01"), "differ": sum(len(v) for v in diff_by_day.values()), "whole_days_missing": sorted(d for d, v in missing_by_day.items() if d >= "2015-01-01" and len(v) >= 60),
       "missing_days": {d: v for d, v in sorted(missing_by_day.items()) if d >= "2015-01-01"}, "differ_days": {d: v for d, v in sorted(diff_by_day.items()) if d >= "2015-01-01"}, "unbalanced": imb[:200], "per_stock": per}
json.dump(out, open(D + "derived/posaudit.json", "w"), separators=(",", ":"))
print("stock-days checked", checked, "complete", ok, "missing", out["missing"], "differ", out["differ"], "unbalanced", len(imb))
dm = sorted(missing_by_day.items(), key=lambda x: -len(x[1]))
print("days with most missing stocks:", [(d, len(v)) for d, v in dm[:15]])
print("distinct days missing:", len(missing_by_day), "distinct days differing:", len(diff_by_day))
dd = sorted(diff_by_day.items(), key=lambda x: -len(x[1]))
print("days with most differing stocks:", [(d, len(v)) for d, v in dd[:10]])
