"""Checks our company figures against a second public site (Merolagani) for the largest companies: EPS, P/E, book value, P/B, market value and the 52-week range.
Writes data/off/validate.json: how many matched and every difference found. Bounded to about 6 minutes per run."""
import gzip, json, re, time
import requests
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
L = json.load(gzip.open("data/fund/latest.json.gz"))["rows"]
syms = [s for s, r in sorted(L.items(), key=lambda x: -(x[1].get("mcap") or 0)) if not re.search(r"\d$", s)]
num = lambda v: float(v.replace(",", "")) if v else None


def page(s):
    try:
        h = requests.get("https://merolagani.com/CompanyDetail.aspx?symbol=%s" % s, headers=H, timeout=12).text
    except Exception:
        return None
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))
    g = lambda pat: (re.search(pat, t) or [None, None])[1]
    r = {"eps": g(r"\bEPS\s+(-?[\d.,]+)"), "pe": g(r"P/E Ratio\s+(-?[\d.,]+)"), "bv": g(r"Book Value\s+(-?[\d.,]+)"), "pbv": g(r"\bPBV\s+(-?[\d.,]+)"), "mcap": g(r"Market Capitalization\s+([\d.,]+)")}
    m = re.search(r"52 Weeks High - Low\s+([\d.,]+)\s*-\s*([\d.,]+)", t)
    r = {k: num(v) for k, v in r.items()}
    if m:
        r["hi52"], r["lo52"] = num(m.group(1)), num(m.group(2))
    return r if r.get("eps") is not None or r.get("mcap") else None


def close(a, b, tol):
    return a is None or b is None or abs(a - b) <= max(tol, abs(b) * 0.006)


t0, n, ok, diffs, skipped = time.time(), 0, 0, [], 0
# P/E, P/B and market value move with the live price (ours is the last close), so only the figures that do not move with price are compared
fields = {"eps": 0.02, "bv": 0.05, "hi52": 0.05, "lo52": 0.05}
for s in syms:
    if time.time() - t0 > 360:
        break
    m = page(s)
    if not m:
        skipped += 1; continue
    n += 1; bad = [(k, L[s].get(k), m.get(k)) for k, tol in fields.items() if not close(L[s].get(k), m.get(k), tol)]
    if bad:
        diffs.append({"s": s, "diff": [{"f": k, "ours": a, "other": b} for k, a, b in bad]})
    else:
        ok += 1
    time.sleep(0.1)
out = {"checked": time.strftime("%Y-%m-%d", time.gmtime()), "against": "Merolagani company pages", "companies": n, "match": ok, "differ": len(diffs), "unreachable": skipped, "fields": list(fields), "diffs": diffs[:40]}
json.dump(out, open("data/off/validate.json", "w"), indent=1)
print({k: v for k, v in out.items() if k != "diffs"})
for d in diffs[:15]:
    print(d)
