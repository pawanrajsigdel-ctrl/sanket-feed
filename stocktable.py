"""One row per listed instrument, with the facts a question usually asks about: what it is (company, mutual fund, debenture, ...), its sector,
price, returns over 1 week to 3 years (adjusted for bonus and right shares), distance from the 52-week high and low, volume, swing, results,
valuation, dividends, promoter/public holding and how much of the public shares a few brokers hold.
data/derived/stocktable.json   {"d": last day, "cols": [...], "rows": {SYMBOL: {...}}}
Used by Ask Sanket to filter, sort and compare stocks ("finance stocks with the lowest price", "banks with P/E under 15"), and to say what an instrument is.
Reads files in this repository only. No network, no database. Run after adj.py and conc.py: python stocktable.py"""
import gzip, json, math, os, re
import datetime as dt

D = "data"


def load(p, default=None):
    try:
        return json.load(gzip.open(p)) if p.endswith(".gz") else json.load(open(p))
    except Exception:
        return default if default is not None else {}


SY = load(f"{D}/derived/symbols.json")
CL = load(f"{D}/off/classification.json")
ADJ = (load(f"{D}/adj/all.json.gz").get("rows") or {})
FUND = (load(f"{D}/fund/latest.json.gz").get("rows") or {})
SH = (load(f"{D}/shares.json.gz").get("rows") or {})
CONC = (load(f"{D}/off/conc.json").get("rows") or {})
DIV = (load(f"{D}/div/all.json.gz").get("rows") or {})
ACTIVE_DAYS = 40


def kind_of(sym, name):
    """What the instrument is. The exchange's own list says 'Equity' for companies; everything else is told apart by its name."""
    c = CL.get(sym)
    n = (name or "").lower()
    if c and c.get("type") == "Equity":
        return "Company share"
    if re.search(r"debenture|rinpatra|bond", n) or re.search(r"D\d{2,4}(_\d+)?$", sym):
        return "Debenture / bond"
    if re.search(r"fund|yojana|kosh|mutual|\bsip\b|scheme|horizon|80-20|unit", n) or sym in ("H8020",):
        return "Mutual fund"
    if sym.endswith("PO") or sym.endswith("P"):
        return "Promoter or other share"
    if c:
        return c.get("type") or "Other"
    return "Other"


def adjusted(rows, sym):
    ev = ADJ.get(sym) or []
    fct = 1.0
    for e in ev:
        fct *= e[1]
    k, out = 0, []
    for r in rows:
        while k < len(ev) and ev[k][0] <= r[0]:
            fct /= ev[k][1]
            k += 1
        out.append(r[4] * fct)
    return out


def pct(a, b):
    return (b / a - 1) * 100 if a else None


def r2(x, n=2):
    return None if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else round(x, n)


def mean(a):
    return sum(a) / len(a) if a else 0.0


def sd(a):
    if len(a) < 5:
        return None
    m = mean(a)
    return (sum((x - m) ** 2 for x in a) / (len(a) - 1)) ** 0.5


files = [f for f in sorted(os.listdir(f"{D}/prices")) if f.endswith(".json.gz")]
data = {}
last_all = ""
for f in files:
    j = load(f"{D}/prices/{f}")
    rows = [r for r in (j.get("rows") or []) if r[4] and r[4] > 0]
    if not rows:
        continue
    s = j.get("s") or f[:-8]
    data[s] = rows
    last_all = max(last_all, rows[-1][0])
LAST = dt.date.fromisoformat(last_all)

out = {}
IPO = {}
for s, rows in data.items():
    last = dt.date.fromisoformat(rows[-1][0])
    if (LAST - last).days > ACTIVE_DAYS:
        continue
    name = (SY.get(s) or {}).get("n") or (CL.get(s) or {}).get("name") or s
    ty = kind_of(s, name)
    sec = (SY.get(s) or {}).get("s") or ""
    if ty != "Company share":
        sec = ty  # the sector given for a fund or debenture is its sponsor's, so it is not used
    ac = adjusted(rows, s)
    ords = [dt.date.fromisoformat(r[0]).toordinal() for r in rows]
    now, nowo = ac[-1], ords[-1]

    def back(days):
        tgt = nowo - days
        if ords[0] > tgt + 4:
            return None
        i = max(0, __import__("bisect").bisect_right(ords, tgt) - 1)
        return pct(ac[i], now)

    row = {"name": name, "sec": sec, "ty": ty, "c": rows[-1][4], "chg": rows[-1][5], "d": rows[-1][0]}
    for k, dd in (("r1w", 7), ("r1m", 30), ("r3m", 91), ("r6m", 182), ("r1y", 365), ("r3y", 1095)):
        row[k] = r2(back(dd))
    yr = [i for i, o in enumerate(ords) if o >= nowo - 365]
    if len(yr) >= 20:
        hi, lo = max(ac[i] for i in yr), min(ac[i] for i in yr)
        row["offhi"] = r2(pct(hi, now))  # 0 or negative: how far below the 52-week high
        row["offlo"] = r2(pct(lo, now))  # how far above the 52-week low
        rets = [pct(ac[i - 1], ac[i]) for i in yr if i > 0]
        row["vola"] = r2(sd([x for x in rets if x is not None]))
        peak, mdd = 0, 0
        for i in yr:
            peak = max(peak, ac[i])
            mdd = min(mdd, ac[i] / peak - 1)
        row["mdd"] = r2(mdd * 100)
    # trader indicators from the adjusted closes: RSI(14, Wilder), distance from the 50 and 200 day averages, and a fresh cross of the 50-day average
    if len(ac) >= 30:
        g = l = 0.0
        for i in range(1, 15):
            d = ac[i] - ac[i - 1]
            g += max(d, 0); l += max(-d, 0)
        g /= 14; l /= 14
        for i in range(15, len(ac)):
            d = ac[i] - ac[i - 1]
            g = (g * 13 + max(d, 0)) / 14; l = (l * 13 + max(-d, 0)) / 14
        row["rsi"] = r2(100.0 if l == 0 else 100 - 100 / (1 + g / l))
    def sma(n, end):
        return sum(ac[end - n + 1:end + 1]) / n if end + 1 >= n else None
    if len(ac) >= 50:
        m50 = sma(50, len(ac) - 1)
        row["m50"] = r2(pct(m50, now))  # % the price is above (+) or below (-) its 50-day average
        for back_i in range(0, 10):  # a fresh cross: price on the other side of the 50-day average within the last 10 sessions
            i = len(ac) - 1 - back_i
            a1, a0 = sma(50, i), sma(50, i - 1) if i >= 50 else None
            if a1 is None or a0 is None:
                break
            if (ac[i] > a1) != (ac[i - 1] > a0):
                row["x50"] = (1 if ac[i] > a1 else -1) * (back_i + 1)  # +n: crossed above n sessions ago, -n: crossed below
                break
    if len(ac) >= 200:
        row["m200"] = r2(pct(sma(200, len(ac) - 1), now))
    q20 = [r[6] or 0 for r in rows[-20:]]
    t20 = [r[7] or 0 for r in rows[-20:]]
    prior = [r[6] or 0 for r in rows[-270:-20]]
    row["vol20"] = round(mean(q20))
    row["tov20"] = round(mean(t20))
    if prior and mean(prior) > 0:
        row["vr"] = r2(mean(q20) / mean(prior))
    row["vol"] = rows[-1][6] or 0  # shares traded on the latest day
    if ty == "Company share" and rows[0][0] > "2011-06-01" and len(ac) > 5:  # first saved day is the listing day only for companies listed after the price record starts
        IPO[s] = [rows[0][0], rows[0][4]] + [r2(pct(ac[0], ac[i])) if len(ac) > i else None for i in (1, 5, 21, 63, 250)]
    row["days"] = len(rows)
    row["since"] = rows[0][0]
    # results and valuation
    fu = (FUND.get(s) or {}) if ty == "Company share" else {}  # a fund's or debenture's "EPS" and "P/E" are not company results
    for k in ("eps", "pe", "bv", "pbv", "mcap", "fy", "q"):
        if fu.get(k) is not None:
            row[k] = fu[k]
    if fu.get("eps") is not None and fu.get("bv"):
        row["roe"] = r2(fu["eps"] / fu["bv"] * 100)  # EPS over book value, for the period reported
    # dividends: the newest fiscal year on record
    dv = (DIV.get(s) or []) if ty == "Company share" else []
    if dv:
        top = max(dv, key=lambda x: str(x[0]))
        fv = (CL.get(s) or {}).get("fv") or 100
        # each archive row is: fiscal year, BONUS %, CASH %, total % (see divhist.py and the Dividends page)
        row["dold"] = [top[0], top[2], top[1]]  # fiscal year, cash, bonus of the newest record, however old
        if str(top[0]) >= "081/082":  # an old record is shown as old, never as a current dividend
            row["dfy"] = top[0]
            row["dcash"] = top[2]
            row["dbonus"] = top[1]
            row["dtot"] = top[3]  # declared dividend, cash plus bonus, as a % of the face value
            if top[2] is not None:
                row["dy"] = r2(top[2] * fv / 100 / rows[-1][4] * 100)  # cash dividend as a share of today's price
    sh = (SH.get(s) or {}) if ty == "Company share" else {}
    if sh.get("listed"):
        row["prom"] = r2(sh["promoter"] / sh["listed"] * 100, 1) if sh.get("promoter") is not None else None
        row["pub"] = r2(sh["public"] / sh["listed"] * 100, 1) if sh.get("public") is not None else None
    cc = CONC.get(s)
    if cc and cc.get("p_pub") is not None:
        row["conc"] = cc["p_pub"]  # the 5 biggest broker positions, as a % of the shares the public holds
    cl = CL.get(s) or {}
    if cl.get("listed"):
        row["lst"] = cl["listed"]
    if cl.get("grp"):
        row["grp"] = cl["grp"]
    out[s] = {k: v for k, v in row.items() if v is not None}

os.makedirs(f"{D}/derived", exist_ok=True)
json.dump({"d": last_all, "rows": out}, open(f"{D}/derived/stocktable.json", "w"), separators=(",", ":"))
from collections import Counter
print("stocktable: %d instruments, last %s; %s" % (len(out), last_all, dict(Counter(v["ty"] for v in out.values()))))

json.dump({"d": last_all, "cols": ["listed", "first_close", "d1", "w1", "m1", "m3", "y1"], "rows": IPO}, open(f"{D}/derived/ipostudy.json", "w"), separators=(",", ":"))
