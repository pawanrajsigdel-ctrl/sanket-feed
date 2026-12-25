"""One-off probe (step 5): ask Sharehub's floorsheet data address for one stock on a past day we are missing. A handful of requests."""
import requests, json, time
S = requests.Session(); S.headers.update({"User-Agent": "Mozilla/5.0 (Sanket data check)", "Accept": "application/json", "Referer": "https://sharehubnepal.com/nepse/floorsheet"})
B = "https://sharehubnepal.com/live/api/v2/floorsheet"
tries = [
    {"Size": 50, "Page": 1, "Symbol": "MEHL", "Date": "2023-10-16"},
    {"size": 50, "page": 1, "symbol": "MEHL", "date": "2023-10-16"},
    {"Size": 50, "Page": 1, "Symbol": "NABIL", "Date": "2026-12-10"},
    {"Size": 50, "Page": 1, "Symbol": "NABIL", "Date": "2020-03-10"},
    {},
]
for p in tries:
    try:
        r = S.get(B, params=p, timeout=40); txt = r.text
        try:
            j = r.json(); d = j.get("data", j); c = d.get("content") if isinstance(d, dict) else d
            print(p, r.status_code, "keys", list(j)[:6] if isinstance(j, dict) else type(j), "rows", len(c) if isinstance(c, list) else None, str(c[:1] if isinstance(c, list) else d)[:350])
        except Exception:
            print(p, r.status_code, txt[:200].replace("\n", " "))
    except Exception as e: print(p, "ERR", e)
    time.sleep(3)
