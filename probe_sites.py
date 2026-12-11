"""One-off probe: can ShareSansar's floorsheet form return a past day for one stock? A handful of requests only. Prints what came back."""
import re, json, sys, time, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0 (Sanket data check; contact techtara.com.np)"
BASE = "https://www.sharesansar.com"
r = S.get(BASE + "/floorsheet", timeout=40); print("page", r.status_code, len(r.text))
tok = re.search(r'name="_token"[^>]*content="([^"]+)"|name="csrf-token"[^>]*content="([^"]+)"|<meta name="_token" content="([^"]+)"', r.text)
token = next((g for g in (tok.groups() if tok else []) if g), None); print("token", bool(token))
opts = re.findall(r'<option value="(\d+)"[^>]*>\s*([A-Z0-9]+)\b', r.text); ids = {s: i for i, s in opts}; print("companies", len(ids), ids.get("MEHL"), ids.get("NABIL"))
print("ajax hints", re.findall(r"url\s*:\s*['\"]([^'\"]*floor[^'\"]*)['\"]", r.text)[:5])
H = {"X-Requested-With": "XMLHttpRequest", "X-CSRF-TOKEN": token or "", "Referer": BASE + "/floorsheet"}
for sym, day in (("MEHL", "2023-10-16"), ("NABIL", "2020-03-10"), ("NABIL", "2026-12-09")):
    cid = ids.get(sym)
    for path in ("/ajaxfloorsheet",):
        p = {"draw": 1, "start": 0, "length": 500, "company": cid, "date": day, "buyer": "", "seller": "", "_token": token}
        try:
            x = S.get(BASE + path, params=p, headers=H, timeout=40)
            try:
                j = x.json(); data = j.get("data", []); print(sym, day, path, x.status_code, "recordsTotal", j.get("recordsTotal"), "rows", len(data), str(data[:1])[:300])
            except Exception:
                print(sym, day, path, x.status_code, x.text[:200].replace("\n", " "))
        except Exception as e:
            print(sym, day, path, "ERR", e)
        time.sleep(3)
