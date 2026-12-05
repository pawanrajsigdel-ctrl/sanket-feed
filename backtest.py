"""Replays the daily pick rules over the stored price history, so the track record is not empty.
Price part only (trend, volume, strength, risk): broker buying is not stored for old days, so this is a stricter, smaller test.
Writes data/off/backtest.json. Reads files only; nothing here touches a database."""
import gzip, json, os, glob, datetime
D = "data"
def gz(p): return json.load(gzip.open(p))
def mean(a): return sum(a) / len(a) if a else 0
def pct(a, b): return (a / b - 1) * 100 if b else 0
def sma(a, n): return mean(a[-n:]) if len(a) >= n else None
def lim(d): return 14.2 if d >= "2026-04-20" else 9.5

def load():
    S = {}
    for p in glob.glob(f"{D}/prices/*.json.gz"):
        j = gz(p); rows = j["rows"]
        if len(rows) < 60: continue
        bars = [dict(d=r[0], o=r[1], h=r[2], l=r[3], c=r[4], chg=r[5], v=r[6], t=r[7]) for r in rows if r[4] and r[4] > 0]
        # remove bonus / right share gaps: the day's own change against the last close shows a jump that is not a price move
        n = len(bars); f = [1.0] * n
        for i in range(1, n):
            ch = bars[i]["chg"]
            if ch is None: continue
            prev = bars[i]["c"] / (1 + ch / 100) if ch > -99 else 0
            c0 = bars[i - 1]["c"]
            if prev > 0 and c0 > 0:
                r = prev / c0
                if abs(r - 1) > 0.015 and 0.3 < r < 3: f[i] = r
        k = 1.0
        for i in range(n - 2, -1, -1):
            k *= f[i + 1]
            if k != 1:
                for key in ("o", "h", "l", "c"): bars[i][key] *= k
        S[j["s"]] = bars
    return S

def analyze(bars, idx20):
    n = len(bars)
    if n < 25: return None
    cl = [b["c"] for b in bars]; c = cl[-1]
    ret5 = pct(c, cl[-6]); ret20 = pct(c, cl[-21]); ret60 = pct(c, cl[-61]) if n > 60 else None
    s20, s50, s180 = sma(cl, 20), sma(cl, 50), sma(cl, 180)
    prior = [b["v"] for b in bars[max(0, n - 23):n - 3]]; last3 = [b["v"] for b in bars[-3:]]
    volx = mean(last3) / mean(prior) if mean(prior) > 0 else 1
    turn5 = mean([b["t"] for b in bars[-5:]])
    hits = sum(1 for i in range(n - 10, n) if i > 0 and abs(pct(cl[i], cl[i - 1])) >= lim(bars[i]["d"]))
    rs = ret20 - idx20
    up = s50 and c > s50 and s20 and s20 > s50 and ret20 > 2
    down = s50 and c < s50 and s20 and s20 < s50 and ret20 < -2
    stretched = c > s180 * 1.5 if s180 else (ret60 or 0) > 60
    stage = "neutral"
    if stretched and ret5 < -3: stage = "distribution"
    elif up: stage = "markup"
    elif down: stage = "decline"
    trend = (8 if s20 and c > s20 else 0) + (8 if s50 and c > s50 else 0) + (6 if s20 and s50 and s20 > s50 else 0)
    trend += 8 if 3 <= ret20 <= 30 else 3 if ret20 > 30 else 0
    vol = 20 if volx >= 2 else 15 if volx >= 1.5 else 10 if volx >= 1.2 else 6 if volx >= 1 else 2
    if ret5 < 0: vol = round(vol * 0.6)
    st = 15 if rs >= 10 else 11 if rs >= 5 else 7 if rs >= 0 else 3 if rs >= -5 else 0
    risk = 0; far = bool(s180 and c > s180 * 1.6)
    if hits >= 3: risk -= 8
    if far: risk -= 10
    if turn5 < 3e6: risk -= 8
    if ret5 > 20: risk -= 6
    if stage == "distribution": risk -= 10
    score = max(0, min(100, round(trend + vol + st + risk)))
    ok = score >= 45 and turn5 >= 3e6 and hits <= 2 and not far and stage not in ("distribution", "decline")
    return score, ok

def main():
    S = load()
    ix = {r[0]: r[4] for r in gz(f"{D}/index/NEPSE.json.gz")["rows"]}
    days = sorted(set(b["d"] for v in S.values() for b in v[-420:]))
    idays = sorted(ix)
    pos = {s: {b["d"]: i for i, b in enumerate(v)} for s, v in S.items()}
    picks = []; last = {}
    for d in days[-380:-5]:
        if d not in ix: continue
        k = idays.index(d)
        if k < 21: continue
        idx20 = pct(ix[d], ix[idays[k - 21]])
        cand = []
        for s, bars in S.items():
            i = pos[s].get(d)
            if i is None or i < 60: continue
            r = analyze(bars[:i + 1], idx20)
            if r and r[1]: cand.append((r[0], s, i))
        cand.sort(reverse=True)
        for sc, s, i in cand[:2]:
            if s in last and (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(last[s])).days < 14: continue
            last[s] = d; bars = S[s]; e = {"d": d, "symbol": s, "score": sc, "entry": round(bars[i]["c"], 2)}
            for h in (5, 10, 20):
                if i + h < len(bars):
                    e[f"r{h}"] = round(pct(bars[i + h]["c"], bars[i]["c"]), 2)
                    j = idays.index(d)
                    e[f"m{h}"] = round(pct(ix[idays[j + h]], ix[d]), 2) if j + h < len(idays) else None
            picks.append(e)
    def agg(h):
        a = [p[f"r{h}"] for p in picks if f"r{h}" in p]; m = [p[f"m{h}"] for p in picks if p.get(f"m{h}") is not None]
        if not a: return {"n": 0}
        return {"n": len(a), "hit": round(100 * sum(x > 0 for x in a) / len(a)), "avg": round(mean(a), 2), "worst": round(min(a), 2), "best": round(max(a), 2),
                "market_avg": round(mean(m), 2) if m else None, "beat": round(100 * sum(1 for p in picks if f"r{h}" in p and p.get(f"m{h}") is not None and p[f"r{h}"] > p[f"m{h}"]) / max(1, len(m)))}
    base = {}
    for h in (5, 10, 20):
        r = [pct(b[i + h]["c"], b[i]["c"]) for b in S.values() for i in range(max(60, len(b) - 420), len(b) - h, 7)]
        base[f"r{h}"] = {"n": len(r), "hit": round(100 * sum(x > 0 for x in r) / len(r)), "avg": round(mean(r), 2)} if r else {"n": 0}
    out = {"base": base, "updated": days[-1], "from": picks[0]["d"] if picks else None, "to": picks[-1]["d"] if picks else None, "picks": len(picks),
           "r5": agg(5), "r10": agg(10), "r20": agg(20), "recent": picks[-12:][::-1],
           "note": "Price rules only: trend, volume, strength against the market and risk. Broker buying is not stored for old days, so this is a test of the price part, with a pass mark of 45 instead of 60. Past results do not promise future results."}
    os.makedirs(f"{D}/off", exist_ok=True)
    json.dump(out, open(f"{D}/off/backtest.json", "w"), separators=(",", ":"))
    print(json.dumps({k: out[k] for k in ("from", "to", "picks", "r5", "r10", "r20")}, indent=1))
if __name__ == "__main__": main()
