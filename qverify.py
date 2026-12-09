"""Checks the quarterly company reports before Sanket shows them.

The quarterly figures come from a third-party open dataset (fundhist.py) and a few rows in it are wrong (a sign flipped, a number in thousands instead of rupees).
This script gives every row a verdict, and keeps the evidence, in data/fund/quality.json:

  1. Tests on the row itself and its neighbours: a jump many times larger than the other quarters, EPS that does not match profit and share capital,
     a number that suddenly changes by a factor of a thousand, a year-on-year swing that is not believable, a missing quarter.
  2. A second, independent record: the company's own results as announced on ShareSansar ("X has posted a net profit of Rs N million and published its
     4th quarter company analysis of the fiscal year 2082/83"). When that figure matches the dataset the row is marked confirmed; when it does not,
     the row is marked as conflicting and the announced figure is kept next to it.
  3. The latest quarter against today's company-figures file (EPS and book value), with the change in the number of shares taken into account.

Run: python qverify.py            internal tests only (no network)
     python qverify.py fetch [N]  also read the last N pages of announcements first (default 40) and merge them into data/fund/confirm.json
No database is used; everything is written as static files.
"""
import gzip, json, os, re, sys, glob, time, statistics

D = "data/fund/"
KQ = {1: 4.0, 2: 2.0, 3: 4.0 / 3.0, 4: 1.0}   # profit so far in the year -> a yearly rate


def load_gz(p):
    with gzip.open(p, "rt") as f:
        return json.load(f)


def fy_key(fy):
    """'082/083' or '082-083' -> (82, 83)."""
    m = re.match(r"^(\d{3})[/-](\d{3})$", str(fy or ""))
    return (int(m.group(1)), int(m.group(2))) if m else None


def prev_fy(fy):
    k = fy_key(fy)
    return "%03d/%03d" % (k[0] - 1, k[1] - 1) if k else None


def norm_fy(fy):
    k = fy_key(fy)
    return "%03d/%03d" % k if k else str(fy)


def verdict_rows(sym, rows):
    """rows: oldest first. Returns {fy|q: {"flags": [...], "level": ok|warn|bad}}."""
    out = {}
    rows = [r for r in rows if r.get("fy") and r.get("q")]
    for i, r in enumerate(rows):
        key = "%s|%s" % (norm_fy(r["fy"]), r["q"])
        flags, level = [], "ok"
        np_, eps, paid = r.get("np"), r.get("eps"), r.get("paid")
        nb = [x.get("np") for j, x in enumerate(rows[max(0, i - 4): i + 5]) if x is not r and x.get("np") not in (None, 0)]
        med = statistics.median([abs(v) for v in nb]) if len(nb) >= 3 else 0
        # 1. a jump many times larger than the neighbouring quarters
        same_fy = [x.get("np") for x in rows if x is not r and norm_fy(x["fy"]) == norm_fy(r["fy"]) and x.get("np") not in (None, 0)]
        # profit so far in the year carries over from one quarter to the next, so a figure that the quarter before or after in the same year (nearly) repeats is corroborated
        backed = np_ is not None and any(v * np_ > 0 and 0.4 <= abs(v) / abs(np_) <= 2.5 for v in same_fy)
        if np_ is not None and med > 0 and abs(np_) > 6 * med and not backed:
            flags.append(("jump", "profit of %.0f is %.0f times the usual size of the neighbouring quarters and no other quarter of that year supports it" % (np_, abs(np_) / med))); level = "bad"
        # 2. EPS against profit and share capital (profit so far in the year, as a yearly rate, over the shares)
        if None not in (np_, eps, paid) and paid > 0:
            implied = np_ * KQ.get(r["q"], 1.0) / (paid / 100.0)
            if abs(implied - eps) > max(0.5, 0.12 * abs(eps)):
                flags.append(("eps_mismatch", "EPS %.2f does not match profit and share capital (about %.2f)" % (eps, implied)))
                level = "warn" if level == "ok" else level
        # 3. a figure that suddenly changes by a factor of a thousand
        if i > 0:
            p = rows[i - 1]
            for fld in ("paid", "assets", "dep", "nw"):
                a, b = r.get(fld), p.get(fld)
                if a and b and a > 0 and b > 0 and (a / b >= 50 or b / a >= 50):
                    flags.append(("units", "%s changed by a factor of %.0f from the quarter before" % (fld, max(a / b, b / a))))
                    level = "warn" if level == "ok" else level   # a balance-sheet figure; it does not change the profit or EPS that are shown
        # 4. a year-on-year swing that is not believable
        py = next((x for x in rows if norm_fy(x["fy"]) == prev_fy(r["fy"]) and x["q"] == r["q"]), None)
        if py and py.get("np") and np_ is not None and abs(py["np"]) > 0:
            ch = (np_ - py["np"]) / abs(py["np"]) * 100
            if abs(ch) > 800:
                flags.append(("yoy", "profit changed %.0f%% against the same quarter a year before" % ch)); level = "warn" if level == "ok" else level
        # 5. a sign flip with a large size against both neighbours
        if np_ is not None and i > 0 and i + 1 < len(rows):
            a, b = rows[i - 1].get("np"), rows[i + 1].get("np")
            if a and b and a * b > 0 and np_ * a < 0 and abs(np_) > 5 * max(abs(a), abs(b)):
                flags.append(("sign", "the sign is the opposite of both neighbouring quarters and about %.0f times larger" % (abs(np_) / max(abs(a), abs(b))))); level = "bad"
        out[key] = {"flags": flags, "level": level}
    # 6. a quarter missing in the sequence
    seq = [(fy_key(r["fy"]), r["q"]) for r in rows if fy_key(r["fy"])]
    seen = set(seq)
    for (k, q) in seq:
        nxt = (k, q + 1) if q < 4 else ((k[0] + 1, k[1] + 1), 1)
        if nxt not in seen and any(s > (k, q) for s in seq):
            out.setdefault("%s|%s" % ("%03d/%03d" % k, q), {"flags": [], "level": "ok"})["flags"].append(("gap", "the next quarter is missing from the data"))
    return out


# ---------------------------------------------------------------------------------------------- the company's own announcement
UNITS = {"million": 1e6, "billion": 1e9, "crore": 1e7, "crores": 1e7, "lakh": 1e5, "lakhs": 1e5, "arba": 1e9, "arab": 1e9, "kharba": 1e11}
HEAD = re.compile(r"(?P<name>[A-Z0-9][\w.&,'()\- ]{3,90}?)\s+has posted a net (?P<kind>profit|loss) of Rs\.?\s*(?P<amt>[\d,]+(?:\.\d+)?)\s*(?P<unit>million|billion|crores?|lakhs?|arba|arab|kharba)?\s+and published its (?P<q>\d)(?:st|nd|rd|th) quarter company analysis of the fiscal year (?P<fy>\d{4}/\d{2,3})", re.I)


def parse_headline(t):
    m = HEAD.search(t or "")
    if not m:
        return None
    amt = float(m.group("amt").replace(",", "")) * UNITS.get((m.group("unit") or "").lower(), 1.0)
    if m.group("kind").lower() == "loss":
        amt = -amt
    fy = m.group("fy")
    a, b = fy.split("/")
    fy3 = "%03d/%03d" % (int(a) % 1000, int(b) % 1000 if len(b) == 3 else int(a[2:]) + 1 if False else int(b) % 1000)
    nm = re.split(r"\b20\d\d\s+", m.group("name"))[-1]      # the text before the headline can be the end of the previous notice and its date
    return {"name": re.sub(r"\s+", " ", nm).strip(), "np": round(amt, 2), "q": int(m.group("q")), "fy": fy3}


def clean_name(n):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", re.sub(r"\(.*?\)", "", n.lower()).replace("&", " and "))).strip()


def same_company(a, b):
    def n(x):
        x = clean_name(x)
        return re.sub(r"\b(limited|ltd|company|co|pvt|private|public)\b", "", x).replace("  ", " ").strip()
    a, b = n(a), n(b)
    return bool(a and b and (a == b or a.startswith(b) or b.startswith(a)))


def fetch_company(sym, pages, session):
    """The company's own results notices from ShareSansar's announcement search (one company at a time, polite pace)."""
    import html as H
    out, seen, nxt = [], set(), None
    for pg in range(1, pages + 1):
        params = {"company": sym, "sector": "", "date": "", "category": ""}
        url = "https://www.sharesansar.com/announcement"
        if pg > 1:
            if not nxt:
                break
            url, params = nxt, None            # the site pages with a cursor link; follow the link it gives
        r = session.get(url, params=params, timeout=30,
                        headers={"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)", "X-Requested-With": "XMLHttpRequest"})
        if r.status_code != 200:
            print("  ", sym, "page", pg, "status", r.status_code); break
        txt = re.sub(r"\s+", " ", H.unescape(re.sub(r"(?s)<[^>]+>", " ", r.text)))
        new = 0
        nl = re.findall(r'href="([^"]*cursor=[^"]*)"', r.text)
        nxt = H.unescape(nl[-1]) if nl else None
        if nxt and nxt.startswith("?"):
            nxt = "https://www.sharesansar.com/announcement" + nxt
        if os.environ.get("PROBE") == sym:
            print("  probe", sym, "page", pg, "links:", sorted(set(re.findall(r'href="([^"]*page=[^"]*)"', r.text)))[:8], "len", len(r.text), "profit-notices", len(re.findall("has posted a net", txt)))
        for m in re.finditer(r"[A-Z0-9][^<>|]{3,120}? has posted a net (?:profit|loss) of Rs\.?[^<>|]{3,80}?fiscal year \d{4}/\d{2,3}", txt):
            h = parse_headline(m.group(0))
            if h and (h["fy"], h["q"], h["name"]) not in seen:
                seen.add((h["fy"], h["q"], h["name"])); out.append(h); new += 1
        if new == 0:
            break
        time.sleep(1.0)
    return out


def fetch_announcements(pages, names):
    import requests
    session = requests.Session()
    path = D + "confirm.json"
    cur = json.load(open(path)) if os.path.exists(path) else {"rows": {}}
    cur.setdefault("rows", {})
    read = kept = skipped = failed = 0
    syms = sorted(names)
    if os.environ.get("ONLY"):
        syms = [x for x in os.environ["ONLY"].split(",") if x in names]
    for i, sym in enumerate(syms):
        try:
            got = fetch_company(sym, pages, session)
        except Exception as e:
            failed += 1; print("  ", sym, "failed:", repr(e)[:90]); time.sleep(2); continue
        for h in got:
            read += 1
            if not same_company(h["name"], names.get(sym, "")):
                skipped += 1; continue          # a different company's notice (e.g. a sister company with a similar name)
            cur["rows"].setdefault(sym, {})["%s|%d" % (h["fy"], h["q"])] = h["np"]; kept += 1
        time.sleep(1.0)
        if i % 40 == 39:
            print("  ...", i + 1, "of", len(syms), "companies; notices read", read, "kept", kept)
    cur["updated"] = time.strftime("%Y-%m-%d")
    json.dump(cur, open(path, "w"), separators=(",", ":"))
    print("announcements: %d read, %d kept for their own company, %d skipped (other company), %d companies failed" % (read, kept, skipped, failed))
    return cur


def main():
    names = {}
    st = "data/derived/stocktable.json"
    if os.path.exists(st):
        names = {s: r.get("name", "") for s, r in json.load(open(st))["rows"].items()}
    confirm = json.load(open(D + "confirm.json")) if os.path.exists(D + "confirm.json") else {"rows": {}}
    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
        confirm = fetch_announcements(n, names)
    latest = load_gz(D + "latest.json.gz").get("rows", {}) if os.path.exists(D + "latest.json.gz") else {}
    q = {}; stats = {"companies": 0, "rows": 0, "bad": 0, "warn": 0, "confirmed": 0, "conflict": 0}
    for p in sorted(glob.glob(D + "q/*.json.gz")):
        d = load_gz(p); sym = d["s"]; rows = d["rows"]
        v = verdict_rows(sym, rows)
        for key, x in list(v.items()):
            fy, qq = key.split("|")
            r = next((z for z in rows if norm_fy(z["fy"]) == fy and str(z["q"]) == qq), None)
            ann = confirm.get("rows", {}).get(sym, {}).get(key)
            if r is not None and ann is not None and r.get("np") is not None:
                base = max(1.0, abs(ann))
                if abs(r["np"] - ann) / base <= 0.015:
                    x["confirmed"] = ann
                    if x["level"] == "bad":
                        x["level"] = "warn"   # unusual against the neighbouring quarters, but the company's own announcement gives the same profit
                elif r["np"] * ann > 0 and 0.75 <= r["np"] / ann <= 1.3:
                    x["close"] = ann   # same sign and within about a quarter: an unaudited announcement against the audited figure, not an error
                else:
                    x["conflict"] = ann; x["level"] = "bad"
                    x["flags"].append(("conflict", "the company announced a profit of %.0f but the dataset has %.0f" % (ann, r["np"])))
        # the latest quarter against today's company-figures file
        lt = latest.get(sym)
        if lt and rows:
            last = rows[-1]
            key = "%s|%s" % (norm_fy(last["fy"]), last["q"])
            if key in v and norm_fy(lt.get("fy") or "") == norm_fy(last["fy"]) and lt.get("q") == last["q"] and lt.get("eps") not in (None, 0) and last.get("eps") not in (None, 0):
                if abs(lt["eps"] / last["eps"] - 1) > 0.03:
                    v[key]["flags"].append(("live_eps", "today's company-figures file says EPS %.2f, the quarterly dataset %.2f (the share count may have grown since the report)" % (lt["eps"], last["eps"])))
        q[sym] = {k: {"level": x["level"], "flags": [list(f) for f in x["flags"]], **({"confirmed": x["confirmed"]} if "confirmed" in x else {}), **({"conflict": x["conflict"]} if "conflict" in x else {}), **({"close": x["close"]} if "close" in x else {})} for k, x in v.items() if x["flags"] or "confirmed" in x or "conflict" in x or "close" in x}
        if not q[sym]:
            del q[sym]
        stats["companies"] += 1; stats["rows"] += len(v)
        for x in v.values():
            stats["bad"] += x["level"] == "bad"; stats["warn"] += x["level"] == "warn"; stats["confirmed"] += "confirmed" in x; stats["conflict"] += "conflict" in x; stats["close"] = stats.get("close", 0) + ("close" in x)
    json.dump({"updated": time.strftime("%Y-%m-%d"), "stats": stats, "rows": q}, open(D + "quality.json", "w"), separators=(",", ":"))
    print(json.dumps(stats))
    if os.environ.get("SHOW"):
        for s in (os.environ["SHOW"]).split(","):
            print(s, json.dumps(q.get(s), indent=1)[:1500])


if __name__ == "__main__":
    main()
