"""Per-company due-diligence facts compiled from files we already hold, plus SEBON's filing status -> data/derived/diligence.json.
Only recorded facts; nothing is estimated."""
import glob, gzip, json, os, datetime
D = "data/"
def J(p, g=False):
    try: return json.load(gzip.open(D + p) if g else open(D + p))
    except Exception: return None
syms = J("derived/symbols.json") or {}
cls = J("off/classification.json") or {}
npl = (J("ext/npl.json") or {}).get("rows", {})
fund = (J("fund/latest.json.gz", True) or {}).get("rows", {})
div = (J("div/all.json.gz", True) or {}).get("rows", {})
fil = J("sebon/filing.json") or {}
today = datetime.date.today(); cut = (today - datetime.timedelta(days=365)).isoformat()
FLAG = {"Insider sale": "insider", "Management change": "mgmt", "Suspension": "susp", "Merger": "merger", "Lock-in ends": "lock"}
notes = {}
for f in sorted(glob.glob(D + "off/cn/20*.json"))[-14:]:
    for r in json.load(open(f)):
        if r[1] >= cut and r[5] in FLAG: notes.setdefault(r[0], []).append([r[1], r[5], r[2][:110]])
out = {}
for s in syms:
    o = {}
    c = cls.get(s) or {}
    if c.get("listed"): o["listed"] = c["listed"]
    if c.get("rating"): o["rating"] = c["rating"]
    if c.get("grp"): o["grp"] = c["grp"]
    fl = (fil.get("rows") or {}).get(s)
    if fl: o["filing"] = {"fy": fil.get("fy"), "s": fl["s"], "d": fl["d"]}
    n = notes.get(s)
    if n:
        n.sort(reverse=True); k = {}
        for _, kind, _t in n: k[FLAG[kind]] = k.get(FLAG[kind], 0) + 1
        o["notes"] = {"count": k, "last": n[:4]}
    dv = div.get(s)
    if dv:
        rows = [[r[0], r[1], r[2], r[3]] for r in dv[:6]]  # fy, bonus %, cash %, total %
        o["div"] = {"rows": rows, "paid5": sum(1 for r in dv[:5] if (r[3] or 0) > 0), "of": min(5, len(dv))}
    p = npl.get(s)
    if p and p.get("npl") is not None: o["npl"] = {"v": p["npl"], "prev": p.get("prev"), "car": p.get("car"), "q": p.get("q")}
    f = fund.get(s)
    if f: o["fund"] = {k: f.get(k) for k in ("eps", "pe", "pbv", "bv", "fy", "q", "asof") if f.get(k) is not None}
    if o: out[s] = o
os.makedirs(D + "derived", exist_ok=True)
json.dump({"updated": today.isoformat(), "filing_fy": fil.get("fy"), "filing_url": fil.get("url"), "rows": out}, open(D + "derived/diligence.json", "w"), ensure_ascii=False, separators=(",", ":"))
print("diligence", len(out), "with filing", sum(1 for v in out.values() if "filing" in v), "with flags", sum(1 for v in out.values() if "notes" in v))
