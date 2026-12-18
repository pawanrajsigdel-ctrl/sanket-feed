"""Keeps data/ext/npl.json (bad loans) and data/ext/quarterly.json (the other quarterly figures) up to date by itself.

Source: ShareHub Nepal's public "first/second/third/fourth quarter analysis" page of each company. It is read once per company with a pause,
at most once a day. Nothing is guessed: a figure is stored only when the page names its quarter and shows the figure for that quarter.

Safety rules
 * A page that cannot be read or understood is skipped; the old file stays as it was.
 * An older quarter never replaces a newer one.
 * Same quarter and a figure that differs by more than 0.10 points from one already checked by hand: the checked one stays and the
   difference is written to data/ext/npl_conflicts.json for a person to look at.
 * Every stored figure carries its quarter and its source link.

Usage:  python nplupdate.py            update everything
        python nplupdate.py check NABIL NICA   only print what is read (nothing is stored)
"""
import json, os, re, sys, time, datetime as dt, requests

BASE = "https://sharehubnepal.com/company/%s/fundamental-analysis/report-analysis"
H = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0; techtara.com.np)", "Accept-Language": "en"}
NE = str.maketrans("०१२३४५६७८९−", "0123456789-")
QN = {"first": 1, "second": 2, "third": 3, "fourth": 4}
KIND = {"Commercial Banks": "commercial", "Development Banks": "development", "Finance": "finance", "Microfinance": "microfinance"}
# sectors whose companies publish a quarterly report we can read here
SECTORS = set(KIND) | {"Life Insurance", "Non Life Insurance", "Hydro Power", "Manufacturing And Processing", "Hotels And Tourism", "Trading", "Investment", "Others", "Other", "Tradings", "Hotels & Tourism"}
# label on the page -> key stored
LABELS = [("npl", r"NPL(?:\s*\([^)]*\))?"), ("car", r"Capital adequacy(?:\s*ratio)?"), ("net_profit", r"Net profit"), ("eps", r"(?:EPS|Earnings per share)(?:[^0-9\n]{0,25})"),
          ("nwps", r"Net worth per share"), ("nii", r"Net interest income"), ("op_profit", r"Operating profit")]
NUM = r"(?:Rs\.?\s*)?(−|-)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(%|crore|arba|lakh)?"


def text_of(html):
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = t.replace("&amp;", "&").replace("&nbsp;", " ").replace("\u2212", "-").translate(NE)
    return re.sub(r"[ \t\r\f\v]+", " ", t)


def quarter_of(t):
    m = re.search(r"(First|Second|Third|Fourth)\s+Quarter\s+Analysis,?\s*FY\s*(20\d\d/\d\d)", t, re.I)
    if m: return QN[m.group(1).lower()], m.group(2)
    m = re.search(r"Q([1-4])\s*(20\d\d/\d\d)", t)
    return (int(m.group(1)), m.group(2)) if m else None


def val(sign, num, unit):
    try: v = float(num.replace(",", ""))
    except ValueError: return None
    return -v if sign else v


def parse(html):
    """-> (quarter, fy, {key: [this, before]}) or None"""
    t = text_of(html); q = quarter_of(t)
    if not q: return None
    out = {}
    for key, lab in LABELS:
        m = re.search(r"(?<![A-Za-z])" + lab + r"\s+" + NUM + r"\s+" + NUM, t, re.I)
        if not m: continue
        g = m.groups()
        # label may have swallowed a group, so take the last 6 groups as (sign, number, unit) x 2
        a, b = val(*g[-6:-3]), val(*g[-3:])
        if a is None or b is None: continue
        if key in ("npl", "car") and not (0 <= a <= 100 and 0 <= b <= 100 or key == "car" and -100 <= a <= 100): continue
        out[key] = [a, b]
    return (q[0], q[1], out) if out else None


def qlabel(q, fy): return "Q%d %s" % (q, fy)


def qkey(label):
    m = re.search(r"Q([1-4])\s*(20\d\d)/(\d\d)", label or "")
    return (int(m.group(2)), int(m.group(1))) if m else (0, 0)


def merge_npl(rows, conflicts, sym, kind, q, fy, v, url, today):
    """Returns 'new' | 'same' | 'older' | 'conflict' | 'skip'"""
    if "npl" not in v: return "skip"
    lab = qlabel(q, fy); npl, prev = v["npl"]; cur = rows.get(sym); src = {"t": "ShareHub: %s %s analysis" % (sym, lab), "u": url}
    if cur and qkey(cur.get("q")) > qkey(lab): return "older"
    if cur and qkey(cur.get("q")) == qkey(lab):
        if abs(cur["npl"] - npl) <= 0.10:
            if not any("sharehubnepal.com" in (s.get("u") or "") for s in cur.get("src", [])): cur.setdefault("src", []).append(src)
            return "same"
        conflicts.append({"symbol": sym, "quarter": lab, "kept": cur["npl"], "other": npl, "other_source": url, "seen": today})
        return "conflict"
    r = {"npl": npl, "prev": prev, "q": lab, "kind": kind, "src": [src], "checked": "read automatically from ShareHub's quarterly analysis; confirm with the company's own report"}
    if "car" in v: r["car"] = v["car"][0]
    rows[sym] = r
    return "new"


def main():
    check = [a.upper() for a in sys.argv[2:]] if len(sys.argv) > 1 and sys.argv[1] == "check" else None
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    st = json.load(open(os.path.join(root, "derived", "stocktable.json")))["rows"]
    syms = [(k, v) for k, v in sorted(st.items()) if v.get("sec") in SECTORS and not re.search(r"\d{2}$", k) and not k.endswith(("P", "PO"))]
    if check: syms = [(k, v) for k, v in syms if k in check]
    npl_p, q_p, c_p = [os.path.join(root, "ext", n) for n in ("npl.json", "quarterly.json", "npl_conflicts.json")]
    npl = json.load(open(npl_p)); rows = npl["rows"]
    qd = json.load(open(q_p)) if os.path.exists(q_p) else {"rows": {}}
    conflicts = []; today = dt.date.today().isoformat(); s = requests.Session(); s.headers.update(H)
    stats = {"read": 0, "new": 0, "same": 0, "older": 0, "conflict": 0, "unreadable": 0}
    for sym, info in syms:
        url = BASE % sym
        try:
            r = s.get(url, timeout=30)
            if r.status_code != 200:
                stats["unreadable"] += 1
                if check: print(sym, "HTTP", r.status_code)
                continue
            p = parse(r.text)
            if check and not p:
                t = text_of(r.text); i = t.lower().find("npl"); print(sym, "not understood; quarter:", quarter_of(t), "| title:", t.strip()[:120].replace("\n", " "), "| near NPL:", t[max(0, i - 60):i + 160].replace("\n", " ") if i >= 0 else "no 'NPL' on page")
        except Exception as e:
            print(" ", sym, "not read:", str(e)[:80]); stats["unreadable"] += 1; time.sleep(2); continue
        time.sleep(2.0)
        if not p: stats["unreadable"] += 1; continue
        q, fy, v = p; stats["read"] += 1; lab = qlabel(q, fy)
        if check: print(sym, lab, v); continue
        old = qd["rows"].get(sym)
        if not old or qkey(old.get("q")) <= qkey(lab):
            qd["rows"][sym] = {"q": lab, "figures": {k: {"now": a, "before": b} for k, (a, b) in v.items()}, "src": url, "seen": today}
        if info.get("sec") in KIND:
            res = merge_npl(rows, conflicts, sym, KIND[info["sec"]], q, fy, v, url, today); stats[res] = stats.get(res, 0) + 1
    print(stats)
    if check: return
    if stats["read"] < 5: print("too few pages understood; nothing stored"); return
    # commercial-bank average: only when almost every bank has reported the same newer quarter
    com = [v for v in rows.values() if v.get("kind") == "commercial"]
    if com:
        newest = max(com, key=lambda v: qkey(v["q"]))["q"]; same = [v["npl"] for v in com if v["q"] == newest]
        if len(same) >= 18 and qkey(newest) > qkey((npl.get("avg", {}).get("commercial_banks", {}).get("as") or "")[:12]):
            npl["avg"] = {"commercial_banks": {"value": round(sum(same) / len(same), 2), "as": "%s simple average of %d commercial banks (worked out by Sanket from the figures here)" % (newest, len(same)), "src": [], "note": "Methods differ between news sites; this is a plain average of the banks' own ratios."}}
    npl["updated"] = today
    qs = [qkey(v["q"]) for v in rows.values()]
    if qs: m = max(qs); npl["period"] = "Latest quarter on file: Q%d FY %d/%02d" % (m[1], m[0], (m[0] + 1) % 100)
    for p_, d_ in ((npl_p, npl), (q_p, {"about": "Quarterly figures read automatically from ShareHub's company quarterly analysis (this quarter and the same quarter a year before). Amounts as printed by the source; check the company report.", "updated": today, **qd})):
        json.dump(d_, open(p_, "w"), indent=1, ensure_ascii=False)
    if conflicts: json.dump({"updated": today, "items": conflicts}, open(c_p, "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
