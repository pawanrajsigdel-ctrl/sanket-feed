"""Learns from the stored prices which conditions at the close were followed by better or worse 10-day results.
For every liquid stock-day in the last ~380 trading days it records simple measures (trend, volume, strength against the market, stretch, distance from the year high),
the pick score, and what the stock did over the next 10 days. Results are grouped into bands and shown with a first-half / second-half check, so a band that only worked in one period is not trusted.
Writes data/off/picklearn.json. Reads files only; nothing here touches a database."""
import json, os, datetime
from backtest import load, gz, mean, pct, sma, lim, analyze, D
H = 10

def feats(bars, i, idx20):
    cl = [b["c"] for b in bars[:i + 1]]; n = len(cl); c = cl[-1]
    if n < 61: return None
    ret20 = pct(c, cl[-21]); ret5 = pct(c, cl[-6])
    s20, s50, s180 = sma(cl, 20), sma(cl, 50), sma(cl, 180)
    prior = [b["v"] for b in bars[max(0, i - 22):i - 2]]; last3 = [b["v"] for b in bars[i - 2:i + 1]]
    volx = mean(last3) / mean(prior) if mean(prior) > 0 else 1
    turn5 = mean([b["t"] for b in bars[i - 4:i + 1]])
    hi = max(b["h"] for b in bars[max(0, i - 249):i + 1])
    return dict(ret20=ret20, ret5=ret5, rs=ret20 - idx20, volx=volx, turn5=turn5, ext=(c / s180) if s180 else None, offhi=pct(c, hi) if hi else None, up50=bool(s50 and c > s50), c=c)

BANDS = {
    "score": [("below 45", lambda f: f["score"] < 45), ("45 to 59", lambda f: 45 <= f["score"] < 60), ("60 to 74", lambda f: 60 <= f["score"] < 75), ("75 and over", lambda f: f["score"] >= 75)],
    "volx": [("under 1× usual", lambda f: f["volx"] < 1), ("1× to 1.5×", lambda f: 1 <= f["volx"] < 1.5), ("1.5× to 2×", lambda f: 1.5 <= f["volx"] < 2), ("2× or more", lambda f: f["volx"] >= 2)],
    "ret20": [("down more than 5% in a month", lambda f: f["ret20"] < -5), ("down 0 to 5%", lambda f: -5 <= f["ret20"] < 0), ("up 0 to 5%", lambda f: 0 <= f["ret20"] < 5), ("up 5 to 15%", lambda f: 5 <= f["ret20"] < 15), ("up 15 to 30%", lambda f: 15 <= f["ret20"] < 30), ("up over 30%", lambda f: f["ret20"] >= 30)],
    "rs": [("lagging the market by 5+ points", lambda f: f["rs"] < -5), ("within 5 points of the market", lambda f: -5 <= f["rs"] < 5), ("ahead of the market by 5 to 15", lambda f: 5 <= f["rs"] < 15), ("ahead of the market by 15+", lambda f: f["rs"] >= 15)],
    "ext": [("under its 180-day average", lambda f: f["ext"] is not None and f["ext"] < 1), ("0 to 15% above it", lambda f: f["ext"] is not None and 1 <= f["ext"] < 1.15), ("15 to 30% above it", lambda f: f["ext"] is not None and 1.15 <= f["ext"] < 1.3), ("over 30% above it", lambda f: f["ext"] is not None and f["ext"] >= 1.3)],
    "offhi": [("within 5% of the year high", lambda f: f["offhi"] is not None and f["offhi"] >= -5), ("5 to 15% below it", lambda f: f["offhi"] is not None and -15 <= f["offhi"] < -5), ("15 to 30% below it", lambda f: f["offhi"] is not None and -30 <= f["offhi"] < -15), ("over 30% below it", lambda f: f["offhi"] is not None and f["offhi"] < -30)],
}
TITLES = {"score": "Pick score", "volx": "Volume (last 3 days against the month before)", "ret20": "Move over the last month", "rs": "Strength against the market", "ext": "Distance above the 180-day average", "offhi": "Distance from the 1-year high"}

def stat(rows):
    if not rows: return {"n": 0}
    a = sorted(r["r"] for r in rows)
    return {"n": len(a), "hit": round(100 * sum(x > 0 for x in a) / len(a)), "avg": round(mean(a), 2), "med": round(a[len(a) // 2], 2)}

def main():
    S = load()
    ix = {r[0]: r[4] for r in gz(f"{D}/index/NEPSE.json.gz")["rows"]}; idays = sorted(ix)
    days = sorted(set(b["d"] for v in S.values() for b in v[-420:]))
    pos = {s: {b["d"]: i for i, b in enumerate(v)} for s, v in S.items()}
    obs = []; today = []
    for di, d in enumerate(days[-380:]):
        if d not in ix: continue
        k = idays.index(d)
        if k < 21: continue
        idx20 = pct(ix[d], ix[idays[k - 21]]); last_day = d == days[-1]
        if not last_day and di % 2: continue
        for s, bars in S.items():
            i = pos[s].get(d)
            if i is None or i < 60: continue
            f = feats(bars, i, idx20)
            if not f or f["turn5"] < 3e6: continue
            a = analyze(bars[:i + 1], idx20); f["score"] = a[0] if a else 0; f["ok"] = bool(a and a[1])
            if last_day:
                today.append(dict(s=s, score=f["score"], ok=f["ok"], ret20=round(f["ret20"], 1), volx=round(f["volx"], 2), rs=round(f["rs"], 1), ext=round(f["ext"], 3) if f["ext"] else None, offhi=round(f["offhi"], 1) if f["offhi"] is not None else None, turn5=round(f["turn5"])))
                continue
            if i + H >= len(bars) or k + H >= len(idays): continue
            f["r"] = pct(bars[i + H]["c"], bars[i]["c"]); f["m"] = pct(ix[idays[k + H]], ix[d]); f["d"] = d; obs.append(f)
    obs.sort(key=lambda x: x["d"]); cut = obs[len(obs) // 2]["d"] if obs else ""
    base = stat(obs); base["a"] = stat([o for o in obs if o["d"] < cut])["avg"]; base["b"] = stat([o for o in obs if o["d"] >= cut])["avg"]
    feat = {}
    for key, bands in BANDS.items():
        rows = []
        for name, fn in bands:
            sel = [o for o in obs if fn(o)]
            st = stat(sel)
            if st["n"]:
                st["a"] = stat([o for o in sel if o["d"] < cut])["avg"] if any(o["d"] < cut for o in sel) else None
                st["b"] = stat([o for o in sel if o["d"] >= cut])["avg"] if any(o["d"] >= cut for o in sel) else None
                st["edge"] = round(st["avg"] - base["avg"], 2)
                st["stable"] = (1 if (st["a"] is not None and st["b"] is not None and st["a"] > base["a"] and st["b"] > base["b"]) else -1 if (st["a"] is not None and st["b"] is not None and st["a"] < base["a"] and st["b"] < base["b"]) else 0) if st["n"] >= 150 else 0
            rows.append({"band": name, **st})
        feat[key] = {"title": TITLES[key], "rows": rows}
    picks = [o for o in obs if o["ok"]]
    COMBOS = [("chase", "The pick rules (strong score, rising, on volume)", lambda f: f["ok"]), ("hot", "Rising over 5% in a month on 1.5× volume or more", lambda f: f["ret20"] >= 5 and f["volx"] >= 1.5),
              ("calm", "Calm: volume under 1.5× usual, month between -5% and +5%, within 5 points of the market", lambda f: f["volx"] < 1.5 and -5 <= f["ret20"] < 5 and -5 <= f["rs"] < 5),
              ("calm_low", "Calm and not stretched: the calm rule, and under 15% above the 180-day average", lambda f: f["volx"] < 1.5 and -5 <= f["ret20"] < 5 and -5 <= f["rs"] < 5 and f["ext"] is not None and f["ext"] < 1.15),
              ("dip", "Small dip: down 0 to 5% in a month, quiet volume, under its 180-day average", lambda f: -5 <= f["ret20"] < 0 and f["volx"] < 1.2 and f["ext"] is not None and f["ext"] < 1)]
    combos = []
    for k2, name2, fn2 in COMBOS:
        sel = [o for o in obs if fn2(o)]; st = stat(sel)
        if st["n"]:
            ya = [o for o in sel if o["d"] < cut]; yb = [o for o in sel if o["d"] >= cut]
            st["a"] = stat(ya).get("avg"); st["b"] = stat(yb).get("avg"); st["na"] = len(ya); st["nb"] = len(yb); st["edge"] = round(st["avg"] - base["avg"], 2)
        combos.append({"k": k2, "name": name2, **st})
    def tmatch(t): return {k2: bool(fn2({**t, "ok": t["ok"], "ext": t["ext"]})) for k2, _, fn2 in COMBOS}
    for t in today:
        t["m"] = tmatch(t); t["b"] = {key: next((j for j, (_, fn_) in enumerate(bands) if fn_(t)), None) for key, bands in BANDS.items()}
    out = {"updated": days[-1], "from": obs[0]["d"] if obs else None, "to": obs[-1]["d"] if obs else None, "horizon": H, "split": cut, "obs": len(obs), "base": base, "pickrules": stat(picks), "market10": round(mean([o["m"] for o in obs]), 2) if obs else None, "features": feat, "combos": combos, "today": today,
           "note": "Every liquid stock-day in the period, every second day, followed for 10 trading days. A band is marked as holding only if it beat the average in both the first and the second half of the period and has at least 150 cases. Past results do not promise future results."}
    os.makedirs(f"{D}/off", exist_ok=True)
    json.dump(out, open(f"{D}/off/picklearn.json", "w"), separators=(",", ":"))
    print(json.dumps({k: out[k] for k in ("from", "to", "obs", "base", "pickrules", "market10")}))
    for c in combos: print(c)
    for k, v in feat.items():
        print(v["title"])
        for r in v["rows"]: print("  ", r["band"], r.get("n"), r.get("hit"), r.get("avg"), "edge", r.get("edge"), "a/b", r.get("a"), r.get("b"), "stable", r.get("stable"))
if __name__ == "__main__": main()
