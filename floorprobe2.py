"""Probe 3: Merolagani and ShareSansar floorsheet for past days (the NEPSE API itself only serves the current day: confirmed by probe 2)."""
import json, os, re, requests, datetime as dt
H = {"User-Agent": "Mozilla/5.0 (Sanket data check)"}
DAYS = ["2026-12-02", "2026-09-01", "2025-06-01", "2024-08-11", "2024-03-10", "2023-10-16", "2020-03-10", "2016-08-08"]
out = {}
def note(k, v): out.setdefault(k, []).append(v); print(k, str(v)[:500], flush=True)
try:
    s = requests.Session(); s.headers.update(H)
    r = s.get("https://merolagani.com/Floorsheet.aspx", timeout=40)
    tg = sorted(set(re.findall(r"__doPostBack\(&#39;([^&]*)&#39;|__doPostBack\('([^']*)'", r.text)))[:12]
    note("merolagani.postbacks", tg)
    hid = {m[0]: m[1] for m in re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', r.text)}
    ids = re.findall(r'id="(ctl00_ContentPlaceHolder1_[A-Za-z0-9_]+)"', r.text); note("merolagani.ids", sorted(set(ids))[:40])
    sch = next((t[0] or t[1] for t in tg if re.search("earch", t[0] or t[1])), None); note("merolagani.search_target", sch)
    for d in DAYS:
        dd = dt.date.fromisoformat(d); data = dict(hid); data["ctl00$ContentPlaceHolder1$txtFloorsheetDateFilter"] = dd.strftime("%m/%d/%Y"); data["__EVENTTARGET"] = sch or ""
        q = s.post("https://merolagani.com/Floorsheet.aspx", data=data, timeout=60)
        trs = re.findall(r"<tr[^>]*>(.*?)</tr>", q.text, re.S); body = [re.sub(r"<[^>]+>", "|", t) for t in trs if "Transact" not in t][:3]
        note("merolagani.day", [d, q.status_code, len(trs), re.findall(r"(\d{4}/\d{2}/\d{2})", q.text)[:3], re.sub(r"\s+", " ", " ".join(body))[:300]])
except Exception as e: note("merolagani.err", repr(e)[:300])
try:
    s = requests.Session(); s.headers.update(H)
    r = s.get("https://www.sharesansar.com/floorsheet", timeout=40)
    note("sharesansar.fs_lines", [l.strip()[:200] for l in r.text.splitlines() if re.search(r"ajax|floorsheet|datatable|DataTable", l, re.I)][:25])
except Exception as e: note("sharesansar.err", repr(e)[:300])
os.makedirs("data/off", exist_ok=True); json.dump(out, open("data/off/floorprobe2.json", "w"), indent=1, default=str)
