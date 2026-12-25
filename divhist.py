"""Dividend, bonus and right-share history for every company, from ShareSansar's published records (collected into an open dataset), checked against a second site (Merolagani)
for the newest year. Saved as one small file the website reads: data/div/all.json.gz.
rows per symbol, newest first: [fiscal year, bonus %, cash %, total %, announced, book close, distributed, bonus listed, status, checked]
  checked: 1 = Merolagani shows the same cash and bonus for that year, 0 = they differ, null = not compared. Percent of the Rs 100 face value."""
import csv, gzip, io, json, os, re, sys, time
import requests
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
SRC = "https://raw.githubusercontent.com/bikakhilesh/dividend-history/master/"
OUT = "data/div"


def fy(v):
    m = re.search(r"(\d{3,4})\s*[/-]\s*(\d{2,4})", v or "")
    return "%03d/%03d" % (int(m.group(1)) % 1000, int(m.group(2)) % 1000) if m else ""


def num(v):
    try:
        x = float(str(v).replace(",", "").strip()); return x
    except Exception:
        return None


def d10(v):
    m = re.search(r"\d{4}-\d{2}-\d{2}", v or ""); return m.group(0) if m else ""


def load(name):
    r = requests.get(SRC + name, headers=H, timeout=60); r.raise_for_status()
    return list(csv.DictReader(io.StringIO(r.text)))


def merolagani(sym):
    """newest fiscal year's cash and bonus percent as shown on the company page"""
    try:
        h = requests.get("https://merolagani.com/CompanyDetail.aspx?symbol=%s" % sym, headers=H, timeout=12).text
    except Exception:
        return None
    out = {}
    for pid, key in (("dividend-panel", "cash"), ("bonus-panel", "bonus")):
        i = h.find('id="%s"' % pid)
        if i < 0:
            continue
        seg = h[i:i + 4000]; j = seg.find("Right Share"); seg = seg[:j] if j > 0 else seg
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", seg))
        for m in re.finditer(r"([\d.,]+)\s*%\s*\(FY:\s*([\d/-]+)\)", txt):
            out.setdefault(fy(m.group(2)), {})[key] = num(m.group(1))
    return out


def main():
    rows = load("dividend_history.csv")
    by = {}
    bad = 0
    for r in rows:
        s = (r.get("Symbol") or "").strip().upper(); f = fy(r.get("Fiscal Year"))
        b, c, t = num(r.get("Bonus (%)")) or 0.0, num(r.get("Cash (%)")) or 0.0, num(r.get("Total (%)"))
        if not s or not f or b < 0 or c < 0 or b > 300 or c > 300 or (t is not None and abs(b + c - t) > 0.06):
            bad += 1; continue
        bc = (r.get("Book Closure Date") or "")
        by.setdefault(s, {})[(f, d10(r.get("Announcement Date")))] = [f, round(b, 4), round(c, 4), round(b + c, 4), d10(r.get("Announcement Date")), d10(bc), d10(r.get("Distribution Date")), d10(r.get("Bonus Listing Date")), "open" if "Closed" not in bc and d10(bc) else "closed" if d10(bc) else "", None]
    allr = {s: sorted(v.values(), key=lambda x: (x[4], x[0]), reverse=True) for s, v in by.items()}
    # second-site check on each company's newest year (soft: a failure leaves the row unchecked)
    ok = diff = skipped = 0
    if "--nocheck" not in sys.argv:
        t0 = time.time()
        for s, L in allr.items():
            if time.time() - t0 > 420:
                skipped += 1; continue
            m = merolagani(s); time.sleep(0.1)
            if not m:
                skipped += 1; continue
            top = L[0]; x = m.get(top[0])
            if not x:
                skipped += 1; continue
            same = (x.get("cash") is None or abs(x["cash"] - top[2]) < 0.06) and (x.get("bonus") is None or abs(x["bonus"] - top[1]) < 0.06)
            top[9] = 1 if same else 0; ok += same; diff += (not same)
    os.makedirs(OUT, exist_ok=True)
    meta = {"updated": time.strftime("%Y-%m-%d", time.gmtime()), "symbols": len(allr), "records": sum(len(v) for v in allr.values()), "dropped": bad, "agree": ok, "differ": diff, "unchecked": skipped,
            "src": "ShareSansar records via an open dataset; newest year compared with Merolagani"}
    with gzip.open(OUT + "/all.json.gz", "wt") as f:
        json.dump({"meta": meta, "rows": allr}, f, separators=(",", ":"))
    try:
        rs = load("right_share_history.csv")
        with gzip.open(OUT + "/right.json.gz", "wt") as f:
            json.dump({"cols": list(rs[0]) if rs else [], "rows": [list(x.values()) for x in rs]}, f, separators=(",", ":"))
    except Exception as e:
        print("right-share file skipped:", repr(e)[:100])
    print(meta)


if __name__ == "__main__":
    main()
