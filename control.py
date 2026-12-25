"""Who controls the free shares: for every stock, the brokers with the largest net buying (all brokers, every trade since the record starts) next to the shares the public holds.
Reads data/pos (permanent broker record), data/shares.json.gz (promoter / public / listed shares) and data/derived/symbols.json (sector). Writes data/derived/control.json.
Net = shares a broker bought minus sold on the exchange: an estimate of how much it has taken in for its clients, not a demat holding (IPO, bonus, right and off-market shares are not trades)."""
import glob, gzip, json, os, collections, datetime as dt
SY = json.load(open("data/derived/symbols.json"))
try: SH = json.load(gzip.open("data/shares.json.gz", "rt")).get("rows", {})
except Exception: SH = {}
rows = {}; last = ""
for p in sorted(glob.glob("data/pos/*/*.json.gz")):
    s = os.path.basename(p)[:-8]
    if s not in SY: continue
    try: r = json.load(gzip.open(p, "rt"))["rows"]
    except Exception: continue
    rows.setdefault(s, []).extend(r)
out = {}
for s, r in rows.items():
    days = sorted({x[0] for x in r})
    if len(days) < 10: continue
    last = max(last, days[-1]); d1 = days[-250] if len(days) > 250 else days[0]; d60 = days[-60] if len(days) > 60 else days[0]
    net = collections.defaultdict(int); net1 = collections.defaultdict(int); b60 = collections.defaultdict(int); tb = tv = 0
    for d, b, bq, sq in r:
        net[b] += bq - sq
        if d >= d1: net1[b] += bq - sq
        if d >= d60: b60[b] += bq
    tv = sum(b60.values())
    top = lambda m, n=15: [[b, v] for b, v in sorted(m.items(), key=lambda kv: -kv[1])[:n] if v > 0]
    sh = SH.get(s) or {}
    t60 = sorted(b60.items(), key=lambda kv: -kv[1])[:5]
    out[s] = {"sec": SY[s].get("s") or "", "pub": sh.get("public"), "lst": sh.get("listed"), "pro": sh.get("promoter"), "from": days[0], "n": len(days),
              "all": top(net), "y1": top(net1), "v60": [tv, [[b, q] for b, q in t60]]}
os.makedirs("data/derived", exist_ok=True)
json.dump({"updated": last, "shares_asof": max((v.get("asof") or "" for v in SH.values()), default=""), "rows": out}, open("data/derived/control.json", "w"), separators=(",", ":"))
print("stocks", len(out), "size KB", os.path.getsize("data/derived/control.json") // 1024, "to", last)

# exchange notices about lock-in (promoter / mutual fund shares), newest first, a few per stock, for the stock page
import re
lk = {}; seen = set()
for f in sorted(glob.glob("data/off/cn/20*.json")):
    try: rr = json.load(open(f))
    except Exception: continue
    for r in rr:
        t = (r[2] or ""); 
        if r[0] not in SY or not (r[5] == "Lock-in ends" or "lock" in t.lower()): continue
        k = (r[0], r[1], t)
        if k in seen: continue
        seen.add(k); lk.setdefault(r[0], []).append([r[1], re.sub(r"\s*\[[A-Z0-9]+\]\s*$", "", t)[:110], re.sub(r"\s+", " ", (r[3] or ""))[:200]])
for k in lk: lk[k] = sorted(lk[k], reverse=True)[:4]
json.dump({"updated": last, "rows": lk}, open("data/derived/lockin.json", "w"), separators=(",", ":"))
print("lock-in notices for", len(lk), "stocks")
