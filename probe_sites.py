"""One-off probe (step 4): find Sharehub's floorsheet data address in its own page scripts. A few requests."""
import re, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0 (Sanket data check)"
B = "https://sharehubnepal.com"
t = S.get(B + "/nepse/floorsheet", timeout=40).text; print("len", len(t))
srcs = re.findall(r'<script[^>]+src="([^"]+)"', t) + re.findall(r'"(/_next/static/[^"]+\.js)"', t)
srcs = list(dict.fromkeys(srcs)); print("scripts", len(srcs))
seen = set()
for s in srcs[:40]:
    u = s if s.startswith("http") else B + s
    try: js = S.get(u, timeout=40).text
    except Exception as e: continue
    for m in re.finditer(r"[\"'`]([^\"'`]{0,120}(?:floorsheet|floor-sheet)[^\"'`]{0,120})[\"'`]", js, re.I):
        v = m.group(1)
        if v not in seen: seen.add(v); print("HIT", u.split("/")[-1][:30], v[:230])
    for m in re.finditer(r"https?://[a-z0-9.-]*sharehub[a-z0-9./_-]*", js, re.I):
        v = m.group(0)
        if "api" in v and v not in seen: seen.add(v); print("API", v[:200])
print("done", len(seen))
