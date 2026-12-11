"""One-off probe (step 2): read ShareSansar's floorsheet page script to find the real data endpoint. A few requests only."""
import re, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0 (Sanket data check)"
BASE = "https://www.sharesansar.com"
t = S.get(BASE + "/floorsheet", timeout=40).text
print("len", len(t))
for m in re.finditer(r"(?i)[^\n]{0,160}(ajax|floorsheet)[^\n]{0,200}", t):
    s = m.group(0).strip()
    if "script" in s.lower() or "url" in s.lower() or "ajax" in s.lower() or "data" in s.lower(): print("HIT", s[:360])
print("SELECT", re.findall(r'<select[^>]*id="([^"]+)"', t)[:8])
i = t.find('id="company"'); print("COMPANY", t[i-100:i+500].replace("\n", " ") if i > 0 else "none")
print("SCRIPTS", re.findall(r'<script[^>]+src="([^"]+)"', t)[-8:])
