"""One-off probe (run by hand on GitHub Actions): can any website return the floorsheet for a past day that no open archive holds?
Prints what each site answers for a few missing days and one known control day. Nothing is stored in the data; the result is written to data/off/floorprobe.json."""
import json, re, sys, inspect, requests, datetime as dt
DAYS = ["2026-12-02", "2020-03-10", "2023-10-16", "2024-03-10", "2016-08-08", "2021-05-17"]   # first one is a recent control day
H = {"User-Agent": "Mozilla/5.0 (Sanket data check; contact via techtara.com.np)"}
out = {}
def note(k, v):
    out.setdefault(k, []).append(v); print(k, "->", str(v)[:400], flush=True)

# 1. NEPSE library: can the official floorsheet be asked for a past business date?
try:
    from nepse import Nepse
    n = Nepse(); n.setTLSVerification(False)
    note("nepse.methods", [m for m in dir(n) if re.search("floor", m, re.I)])
    try: note("nepse.getFloorSheet.source", inspect.getsource(n.getFloorSheet)[:1500])
    except Exception as e: note("nepse.src.err", repr(e)[:200])
    for m in dir(n):
        if re.search("floor", m, re.I) and callable(getattr(n, m)):
            try: note("nepse.sig." + m, str(inspect.signature(getattr(n, m))))
            except Exception: pass
except Exception as e: note("nepse.err", repr(e)[:300])

# 2. Merolagani: floorsheet page with a date filter
try:
    s = requests.Session(); s.headers.update(H)
    r = s.get("https://merolagani.com/Floorsheet.aspx", timeout=40); note("merolagani.get", [r.status_code, len(r.text)])
    fields = re.findall(r'name="([^"]+)"[^>]*id="[^"]*"', r.text)
    note("merolagani.inputs", [f for f in fields if re.search("date|Floor|search|btn", f, re.I)][:20])
    hid = {m[0]: m[1] for m in re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', r.text)}
    dname = next((f for f in fields if re.search("DateFilter|txtDate|FloorsheetDate", f, re.I)), None)
    bname = next((f for f in fields if re.search("lbtnSearch|btnSearch|Search", f, re.I)), None)
    note("merolagani.names", [dname, bname])
    if dname and bname:
        for d in DAYS:
            dd = dt.date.fromisoformat(d); data = dict(hid); data[dname] = dd.strftime("%m/%d/%Y"); data[bname] = "Search"
            q = s.post("https://merolagani.com/Floorsheet.aspx", data=data, timeout=60)
            rows = len(re.findall(r"<tr", q.text)); tot = re.findall(r"Total (?:Amount|Quantity)[^<]{0,60}<[^>]*>([^<]+)", q.text)[:2]
            note("merolagani.day", [d, q.status_code, rows, tot, re.findall(r"No (?:data|record)[^<]{0,60}", q.text)[:1]])
except Exception as e: note("merolagani.err", repr(e)[:300])

# 3. ShareSansar: find the ajax endpoint behind the floorsheet table
try:
    s = requests.Session(); s.headers.update(H)
    r = s.get("https://www.sharesansar.com/floorsheet", timeout=40); note("sharesansar.get", [r.status_code, len(r.text)])
    note("sharesansar.ajax", sorted(set(re.findall(r"""['"]([^'"]*ajax[^'"]*floor[^'"]*)['"]""", r.text, re.I)))[:10])
    note("sharesansar.scripts", re.findall(r'<script[^>]+src="([^"]+)"', r.text)[:12])
    tok = re.search(r'name="_token"\s+content="([^"]+)"|csrf-token"\s+content="([^"]+)"', r.text); note("sharesansar.token", bool(tok))
    ep = re.search(r"""url\s*:\s*['"]([^'"]*floorsheet[^'"]*)['"]""", r.text, re.I); note("sharesansar.url", ep.group(1) if ep else None)
    if ep:
        url = ep.group(1) if ep.group(1).startswith("http") else "https://www.sharesansar.com" + ep.group(1)
        for d in DAYS:
            q = s.get(url, params={"draw": 1, "start": 0, "length": 20, "date": d, "company": "", "buyer": "", "seller": ""}, headers={"X-Requested-With": "XMLHttpRequest"}, timeout=60)
            note("sharesansar.day", [d, q.status_code, q.text[:200]])
except Exception as e: note("sharesansar.err", repr(e)[:300])

# 4. Sharehub: look in the page scripts for the data API it calls
try:
    r = requests.get("https://sharehubnepal.com/nepse/floorsheet", headers=H, timeout=40); note("sharehub.get", [r.status_code, len(r.text)])
    js = sorted(set(re.findall(r'/_next/static/[^"\']+\.js', r.text)))[:40]; found = set()
    for u in js:
        try: t = requests.get("https://sharehubnepal.com" + u, headers=H, timeout=40).text
        except Exception: continue
        for m in re.findall(r"https?://[a-z0-9.\-]+/api[^\"'`\s]{0,80}|/api/[a-z0-9/_\-]*floor[a-z0-9/_\-]*|[a-z0-9/_\-]*floorsheet[a-z0-9/_\-?=&]*", t, re.I): found.add(m)
    note("sharehub.api", sorted(found)[:40])
except Exception as e: note("sharehub.err", repr(e)[:300])
import os
os.makedirs("data/off", exist_ok=True); json.dump(out, open("data/off/floorprobe.json", "w"), indent=1)
