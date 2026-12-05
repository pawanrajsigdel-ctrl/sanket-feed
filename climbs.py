"""Every stock's biggest climb (lowest close to a later highest close within about three years, prices adjusted for bonus and right shares), read from the price archive in this repository.
data/derived/climbs.json   {"d": last day, "rows": {SYMBOL: [low day, low adj, high day, high adj, times, low as traded, high as traded, days, now as traded, now adj, avg volume in the climb, avg volume in the year before, last day]}}
Used by Ask Sanket to answer "which other stocks did a run like that". No network, no database. Run after derive.py: python climbs.py"""
import gzip, json, os
import datetime as dt
WINDOW = 1100  # calendar days


def load(p):
    try:
        return json.load(gzip.open(p))
    except Exception:
        return {}


adj = (load("data/adj/all.json.gz").get("rows") or {})
rows_out, last_all = {}, ""
for f in sorted(os.listdir("data/prices")):
    if not f.endswith(".json.gz"):
        continue
    d = load("data/prices/" + f)
    s = d.get("s") or f[:-8]
    rows = d.get("rows") or []
    if len(rows) < 120:
        continue
    ev = adj.get(s) or []
    fct = 1.0
    for e in ev:
        fct *= e[1]
    k, ac = 0, []
    for r in rows:
        while k < len(ev) and ev[k][0] <= r[0]:
            fct /= ev[k][1]
            k += 1
        ac.append(r[4] * fct)
    # the biggest climb inside any window of about three years (a run, not a lifetime), lowest close to a later highest close
    from collections import deque
    ords = [dt.date.fromisoformat(r[0]).toordinal() for r in rows]
    best, dq = (0, 0, 1.0), deque()
    for j in range(len(rows)):
        while dq and ords[j] - ords[dq[0]] > WINDOW:
            dq.popleft()
        if dq and j - dq[0] >= 5 and ac[dq[0]] > 0 and ac[j] / ac[dq[0]] > best[2]:
            best = (dq[0], j, ac[j] / ac[dq[0]])
        while dq and ac[dq[-1]] >= ac[j]:
            dq.pop()
        dq.append(j)
    i, j, m = best
    if m < 1.5:
        continue
    vd = [r[6] or 0 for r in rows[i:j + 1]]
    vb = [r[6] or 0 for r in rows[max(0, i - 250):i]]
    last_all = max(last_all, rows[-1][0])
    rows_out[s] = [rows[i][0], round(ac[i], 2), rows[j][0], round(ac[j], 2), round(m, 2), rows[i][4], rows[j][4], ords[j] - ords[i],
                   rows[-1][4], round(ac[-1], 2), round(sum(vd) / len(vd)), round(sum(vb) / len(vb)) if vb else 0, rows[-1][0]]
os.makedirs("data/derived", exist_ok=True)
json.dump({"d": last_all, "rows": rows_out}, open("data/derived/climbs.json", "w"), separators=(",", ":"))
top = sorted(rows_out.items(), key=lambda x: -x[1][4])[:8]
print("climbs: %d stocks, last %s; top: %s" % (len(rows_out), last_all, [(s, v[4]) for s, v in top]))
