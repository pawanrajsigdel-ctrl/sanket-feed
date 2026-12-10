"""Broker alerts for the latest trading day, written to data/alerts/latest.json (plain JSON, read by the Sanket page straight from GitHub).
For every stock it follows each broker's running net position over all days since 2015 (the daily top net buyers and sellers kept in data/story) and flags:
  selling  - a broker that built a position and is now net selling it
  outside  - a broker selling far more than it ever bought here, with little history in the stock (shares came from elsewhere)
  first    - a broker net buying a stock for the first time
  building - a broker still adding strongly to a position
These are patterns in the open floorsheet, which has no client ids. They are not proof of who is behind a broker, and not advice."""
import glob, gzip, json, os, re, sys, datetime as dt

WIN = 20
WINS = [3, 5, 10, 20, 40, 60, 120, 250]  # trading days the page lets the reader choose

# Prices and share counts are put into today's terms: a bonus or right issue lowers the price and raises the number of shares, so an old buy at Rs 647 before
# several bonus issues is not a Rs 647 cost today. Factors come from data/adj/all.json.gz (see adj.py): price after / price before the ex-date.
try:
    ADJ = json.load(gzip.open("data/adj/all.json.gz", "rt", encoding="utf-8")).get("rows", {})
except Exception:
    ADJ = {}


def fac(sym, day):
    """Product of the factors of every adjustment whose ex-date is after `day` (1.0 if none)."""
    f = 1.0
    for ev in ADJ.get(sym, []):
        if ev[0] > day:
            f *= ev[1]
    return f or 1.0


def load(sym):
    days = []
    for f in sorted(glob.glob("data/story/y/*/%s.json.gz" % sym)):
        try:
            days += json.load(gzip.open(f, "rt", encoding="utf-8")).get("days", [])
        except Exception:
            pass
    seen, out = set(), []
    for d in sorted(days, key=lambda x: x["d"]):
        if d["d"] not in seen:
            seen.add(d["d"]); out.append(d)
    return out


def analyse(sym, days, WIN=WIN):
    if len(days) < WIN + 10:
        return []
    cut = len(days) - WIN
    F = [fac(sym, d["d"]) for d in days]
    win_q = sum(d["qty"] / F[cut + j] for j, d in enumerate(days[cut:]))
    last = days[-1]
    px = last.get("close") or last.get("vwap") or 0
    B = {}
    for i, d in enumerate(days):
        inw = i >= cut
        for side, sign in (("nb", 1), ("ns", -1)):
            for row in d.get(side, []):
                b, q, a = row[0], row[1] / F[i], (row[2] if len(row) > 2 else 0) * F[i]
                x = B.setdefault(b, {"prior": 0, "win": 0, "cum": 0, "seen_before": 0, "buy_q": 0, "buy_v": 0, "sell_q": 0})
                x["cum"] += sign * q
                if inw:
                    x["win"] += sign * q
                else:
                    x["prior"] += sign * q
                    x["seen_before"] += 1
                if sign > 0:
                    x["buy_q"] += q; x["buy_v"] += q * a
                else:
                    x["sell_q"] += q
    out = []
    big = max(1.0, win_q * 0.01)
    p0 = days[cut - 1].get("close") or days[cut - 1].get("vwap") or 0
    chg = round((px / (p0 * F[cut - 1]) - 1) * 100, 1) if px and p0 else None  # the stock's price move over the window, bonus-adjusted
    for b, x in B.items():
        avg = x["buy_v"] / x["buy_q"] if x["buy_q"] else 0
        rec = {"s": sym, "b": b, "win": round(x["win"]), "prior": round(x["prior"]), "avg": round(avg, 1), "px": px, "adj": True,
               "pnl": round((px / avg - 1) * 100, 1) if avg and px else None, "val": round(abs(x["win"]) * px),
               "pct": round(abs(x["win"]) / win_q * 100, 1) if win_q else None, "chg": chg}
        if x["prior"] > 0 and x["win"] < 0 and -x["win"] >= big and -x["win"] >= 0.1 * x["prior"]:
            out.append({**rec, "k": "selling"})
        if x["win"] < 0 and -x["win"] >= big and x["cum"] < 0 and x["buy_q"] < 0.25 * x["sell_q"] and x["seen_before"] <= 6:
            out.append({**rec, "k": "outside"})
        if x["prior"] <= 0 and x["seen_before"] == 0 and x["win"] > 0 and x["win"] >= 0.02 * win_q:
            out.append({**rec, "k": "first"})
        if x["prior"] > 0 and x["win"] > 0 and x["win"] >= 0.05 * win_q:
            out.append({**rec, "k": "building"})
    return out


def main():
    # ordinary shares only: promoter shares (…PO), preference shares (…P) and anything with digits (debentures, bonds, mutual funds) behave differently
    syms = sorted(s for s in (os.path.basename(f)[:-8] for f in glob.glob("data/story/*.json.gz") if not f.endswith("index.json")) if not re.search(r"\d|PO$|P$", s))
    items, day, multi = [], "", {w: [] for w in WINS}
    for s in syms:
        days = load(s)
        if days:
            day = max(day, days[-1]["d"])
        items += analyse(s, days)
        for w in WINS:
            if w != WIN:
                multi[w] += analyse(s, days, w)
    # only stocks traded on the latest day, biggest rupee amounts first, at most 12 of each kind
    keep = []
    for k in ("selling", "outside", "first", "building"):
        keep += sorted([i for i in items if i["k"] == k], key=lambda i: -i["val"])[:12]
    os.makedirs("data/alerts", exist_ok=True)
    top12 = lambda L: [x for k in ("selling", "outside", "first", "building") for x in sorted([i for i in L if i["k"] == k], key=lambda i: -i["val"])[:12]]
    wins = {str(w): (keep if w == WIN else top12(multi[w])) for w in WINS}
    # what is new since the last close: keep the previous day's file and flag items that were not in it
    prev, prev_day = set(), ""
    try:
        old = json.load(open("data/alerts/latest.json", encoding="utf-8"))
        if old.get("d") and old["d"] != day:
            json.dump(old, open("data/alerts/prev.json", "w", encoding="utf-8"), separators=(",", ":"))
            prev_day = old["d"]; prev = {(i["s"], i["b"], i["k"]) for i in old.get("items", [])}
        else:
            try:
                o2 = json.load(open("data/alerts/prev.json", encoding="utf-8")); prev_day = o2.get("d", ""); prev = {(i["s"], i["b"], i["k"]) for i in o2.get("items", [])}
            except Exception:
                pass
    except Exception:
        pass
    for i in keep:
        i["new"] = bool(prev_day) and (i["s"], i["b"], i["k"]) not in prev
    with open("data/alerts/latest.json", "w", encoding="utf-8") as f:
        json.dump({"d": day, "prev": prev_day, "window": WIN, "built": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "items": keep}, f, separators=(",", ":"))
    # every window in one small file, for the period choice on the page (the 20-day list above is also the one the old pages read)
    with open("data/alerts/windows.json", "w", encoding="utf-8") as f:
        json.dump({"d": day, "prev": prev_day, "wins": wins}, f, separators=(",", ":"))
    print("alerts:", len(keep), "for", day, "new:", sum(1 for i in keep if i.get("new")), {k: sum(1 for i in keep if i["k"] == k) for k in ("selling", "outside", "first", "building")})


if __name__ == "__main__":
    main()
