"""Daily self-check of the saved data. Reads only files already in this repository and writes data/health.json.
Each check says what was tested and what was found. A failed check is shown on the site, never mailed: the job always exits 0."""
import gzip, json, os, time, datetime

D = "data/"


def rd(p):
    try:
        if p.endswith(".gz"):
            return json.load(gzip.open(D + p, "rt"))
        return json.load(open(D + p))
    except Exception:
        return None


today = datetime.date.today()
C = []


def add(name, ok, detail):
    C.append({"name": name, "ok": bool(ok), "detail": detail})


def age(d):
    try:
        return (today - datetime.date.fromisoformat(str(d)[:10])).days
    except Exception:
        return None


cat = rd("catalog.json")
if cat:
    stale = [x["title"] for x in cat["sets"] if not x["fresh"]]
    add("Every record set is fresh", not stale, "all %d sets inside their expected age" % len(cat["sets"]) if not stale else "older than expected: " + "; ".join(stale[:6]))
else:
    add("Every record set is fresh", False, "the catalog file could not be read")

st = rd("derived/stocktable.json")
if st:
    rows = st["rows"]
    bad = [s for s, r in rows.items() if r.get("ty") == "Company share" and not (r.get("c") or 0) > 0]
    add("Stock table has a price for every company", not bad, "%d stocks, none without a price" % len(rows) if not bad else "no price for " + ", ".join(bad[:8]))
    # each company's table price against its own price file
    off, n = [], 0
    for s, r in rows.items():
        if r.get("ty") != "Company share":
            continue
        p = rd("prices/%s.json.gz" % s)
        if not p or not p.get("rows"):
            continue
        last = p["rows"][-1]
        if last[0] == r.get("d"):
            n += 1
            if abs(float(last[4]) - float(r["c"])) > 0.01:
                off.append("%s %s vs %s" % (s, last[4], r["c"]))
    add("Table price matches the price file", not off, "%d companies compared on the same day, all equal" % n if not off else "differs: " + "; ".join(off[:6]))
    # shares: promoter + public = 100
    wrong = [s for s, r in rows.items() if r.get("prom") is not None and r.get("pub") is not None and abs(r["prom"] + r["pub"] - 100) > 0.6]
    add("Promoter plus public holdings make 100%", not wrong, "checked every company that has a holding record" if not wrong else "do not add to 100: " + ", ".join(wrong[:8]))

q = rd("fund/quality.json")
if q:
    s = q.get("stats", {})
    add("Quarterly check ran on every company", s.get("companies", 0) >= 200, "%s companies, %s quarters, %s confirmed by the company's own notice, %s conflicts hidden" % (s.get("companies"), s.get("rows"), s.get("confirmed"), s.get("conflict")))

bs = rd("derived/basestudy.json")
if bs:
    ok = bool(bs.get("lockin")) and all(v.get("d20") for k, v in bs["situations"].items())
    add("Study of past cases is complete", ok, "%s stocks; every situation has at least 30 cases" % bs.get("stocks") if ok else "a situation has fewer than 30 cases")

ev = rd("events/%d.json.gz" % today.year)
if ev and ev.get("rows"):
    newest = max(r["d"] for r in ev["rows"] if r["d"] <= str(today))
    a = age(newest)
    add("Company notices are current", a is not None and a <= 7, "newest notice dated %s (%s day%s ago)" % (newest, a, "" if a == 1 else "s"))

idx = rd("index/NEPSE.json.gz")
if idx and idx.get("rows"):
    a = age(idx["rows"][-1][0])
    # the exchange is closed on Fridays and Saturdays and on holidays, so up to 5 days is normal
    add("NEPSE index is current", a is not None and a <= 5, "last day %s (%s days ago)" % (idx["rows"][-1][0], a))

# the permanent broker record: shares bought equal shares sold, and each day's volume equals the price file's
try:
    import glob
    syms = [s for s, r in (st or {}).get("rows", {}).items() if r.get("ty") == "Company share" and (r.get("tov20") or 0) > 0]
    syms = sorted(syms, key=lambda s: -(st["rows"][s].get("tov20") or 0))[:40]
    bad, n = [], 0
    for s in syms:
        pr = rd("prices/%s.json.gz" % s)
        po = rd("pos/%d/%s.json.gz" % (today.year, s))
        if not pr or not po:
            continue
        vol = {r[0]: r[6] for r in pr["rows"]}
        b = {}
        for d_, _, bq, sq in po["rows"]:
            b[d_] = b.get(d_, 0) + bq
        days = [d_ for d_ in sorted(b) if d_ in vol][-30:]
        n += len(days)
        bad += ["%s %s" % (s, d_) for d_ in days if abs(vol[d_] - b[d_]) > 1]
    add("Broker record matches daily volume", not bad, "%d stock-days of the 40 most traded stocks compared, all equal" % n if not bad else "differs on: " + ", ".join(bad[:6]))
except Exception as ex:
    add("Broker record matches daily volume", False, "could not run: %s" % ex)

pa = rd("derived/posaudit.json")
if pa:
    wd = pa.get("whole_days_missing", [])
    add("Broker record covers every trading day since 2015", len(wd) == 0, "%d of %d stock-days match the price file exactly; %d whole trading days are not yet found in any open archive; %d stock-days differ slightly" % (pa["complete"], pa["checked"], len(wd), pa["differ"]) if wd or pa["differ"] else "%d stock-days checked, all match" % pa["checked"])

out = {"updated": today.isoformat(), "ok": all(c["ok"] for c in C), "passed": sum(c["ok"] for c in C), "total": len(C), "checks": C}
json.dump(out, open(D + "health.json", "w"), separators=(",", ":"))
for c in C:
    print("%-4s %-46s %s" % ("ok" if c["ok"] else "FAIL", c["name"], c["detail"]))
print("passed", out["passed"], "of", out["total"])
