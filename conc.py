"""Broker concentration of every stock: the brokers' estimated net holding since the first trading day (daily top net buyers minus top net sellers, summed),
as a share of the shares the public holds and of all shares traded, and whether the biggest holders are still adding or have started selling.
Reads data/story/y/<year>/<SYMBOL>.json.gz and data/story/<SYMBOL>.json.gz; writes data/off/conc.json. No database."""
import glob, gzip, json, os, datetime as dt

SY = json.load(open("data/derived/symbols.json"))
try:
    SH = json.load(gzip.open("data/shares.json.gz", "rt")).get("rows", {})
except Exception:
    SH = {}
files = {}
for p in glob.glob("data/story/y/*/*.json.gz"):
    files.setdefault(os.path.basename(p)[:-8], []).append(p)
for p in glob.glob("data/story/*.json.gz"):
    files.setdefault(os.path.basename(p)[:-8], []).append(p)
out, upto = {}, ""
for s, ps in files.items():
    if s not in SY:
        continue
    days = {}
    for p in sorted(ps):
        try:
            for d in json.load(gzip.open(p, "rt")).get("days", []):
                days[d["d"]] = d  # the recent file comes last and wins
        except Exception:
            pass
    if len(days) < 20:
        continue
    ds = sorted(days)
    cum, w20, w5, tot = {}, {}, {}, 0.0
    c1, tot1 = {}, 0.0
    for i, d in enumerate(ds):
        x = days[d]
        tot += float(x.get("qty") or 0)
        y1 = i >= len(ds) - 245
        if y1: tot1 += float(x.get("qty") or 0)
        for b, q, *_ in x.get("nb") or []:
            cum[b] = cum.get(b, 0) + q
            if y1: c1[b] = c1.get(b, 0) + q
            if i >= len(ds) - 20: w20[b] = w20.get(b, 0) + q
            if i >= len(ds) - 5: w5[b] = w5.get(b, 0) + q
        for b, q, *_ in x.get("ns") or []:
            cum[b] = cum.get(b, 0) - q
            if y1: c1[b] = c1.get(b, 0) - q
            if i >= len(ds) - 20: w20[b] = w20.get(b, 0) - q
            if i >= len(ds) - 5: w5[b] = w5.get(b, 0) - q
    pos = sorted(((q, b) for b, q in cum.items() if q > 0), reverse=True)
    if not pos or tot <= 0:
        continue
    top = pos[:5]
    sh = SH.get(s) or {}
    pub = float(sh.get("public") or 0) or float(sh.get("listed") or 0)
    held = sum(q for q, _ in top)
    allpos = sum(q for q, _ in pos)
    rows = []
    for q, b in top:
        prior = q - w20.get(b, 0)
        rows.append([b, round(q), round(w20.get(b, 0)), round(w5.get(b, 0)), 1 if (prior > 0 and w20.get(b, 0) < -0.1 * prior) else 0])
    p1 = sorted(((q, b) for b, q in c1.items() if q > 0), reverse=True)[:5]
    h1 = sum(q for q, _ in p1)
    r1 = []
    for q, b in p1:
        prior = q - w20.get(b, 0)
        r1.append([b, round(q), round(w20.get(b, 0)), round(w5.get(b, 0)), 1 if (prior > 0 and w20.get(b, 0) < -0.1 * prior) else 0])
    out[s] = {"top1": r1, "held1": round(h1), "tot1": round(tot1), "p_pub1": round(h1 / pub * 100, 1) if pub else None, "p_tr1": round(h1 / tot1 * 100, 1) if tot1 else None, "sell1": sum(r[4] for r in r1),
              "top": rows, "held": round(held), "pub": round(pub), "tot": round(tot), "from": ds[0], "to": ds[-1], "n": len(ds),
              "p_pub": round(held / pub * 100, 1) if pub else None, "p_tr": round(held / tot * 100, 1), "p_pos": round(held / allpos * 100, 1) if allpos else None,
              "sell": sum(r[4] for r in rows)}
    upto = max(upto, ds[-1])
os.makedirs("data/off", exist_ok=True)
json.dump({"updated": upto, "rows": out}, open("data/off/conc.json", "w"), separators=(",", ":"))
print("conc: %d stocks" % len(out))
