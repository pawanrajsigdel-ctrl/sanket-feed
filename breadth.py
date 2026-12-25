# How many stocks rose and fell on each trading day (shares only, no debentures or funds), from the saved day files. Feeds the breadth chart on the home page.
import json, gzip, glob, collections, os, re
days = collections.OrderedDict()
for p in sorted(glob.glob("data/day/*.json.gz")):
    for d, s, o, h, l, c, chg, qty, amt in json.load(gzip.open(p, "rt"))["rows"]:
        if re.search(r"\d$", s) or not qty: continue
        a = days.setdefault(d, [0, 0, 0, 0, 0])
        if chg is None: continue
        if chg > 0: a[0] += 1
        elif chg < 0: a[1] += 1
        else: a[2] += 1
        if chg >= 9.5: a[3] += 1
        if chg <= -9.5: a[4] += 1
rows = [[d] + v for d, v in days.items() if sum(v[:3]) >= 50][-1300:]
os.makedirs("data/off", exist_ok=True)
json.dump({"cols": ["d", "adv", "dec", "flat", "upc", "loc"], "rows": rows}, open("data/off/breadth.json", "w"), separators=(",", ":"))
print("breadth:", len(rows), "days, last", rows[-1] if rows else None)
