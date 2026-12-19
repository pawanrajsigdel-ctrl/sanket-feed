"""Probe: what SEBON publishes per company. Prints page tables with their links and the first lines of key PDFs."""
import re, io, sys, requests
H = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}
B = "https://sebon.gov.np/"
PAGES = ["ipo-approved", "right-share-approved", "bonus-share-segistered", "promoted-share-converted", "securities-registered", "public-issues-data", "enforcements/securities-trading-supervision", "enforcements/stock-broker-supervision", "prospectus", "notices", "ipo-pipeline", "mutual-fund-schemes"]
def rows(html):
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        links = re.findall(r'href="([^"]+)"', tr)
        out.append((cells, links))
    return out
for p in PAGES:
    try:
        r = requests.get(B + p, headers=H, timeout=40); print(f"\n=== {p} {r.status_code} {len(r.text)}")
        rs = rows(r.text); print("rows", len(rs))
        for c, l in rs[:6]: print(" ", c[:5], [x for x in l if "upload" in x][:2])
        if not rs:
            t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>|<style.*?</style>", "", r.text, flags=re.S))); print(t[:600])
    except Exception as e: print("ERR", p, e)
try:
    from pypdf import PdfReader
except Exception:
    import subprocess; subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pypdf"]); from pypdf import PdfReader
for u in ["uploads/2026/08/26/nAaXO2pZdTJ4sAA45GYcwCsnMmECqVebEdgP09gE.pdf", "uploads/2024/08/25/dgyaylej9idfvjLjKFs4ofGpkSq1S0sFG4IvNpRD.pdf"]:
    try:
        r = requests.get(B + u, headers=H, timeout=60); print(f"\n=== PDF {u} {r.status_code} {len(r.content)}")
        rd = PdfReader(io.BytesIO(r.content)); print("pages", len(rd.pages))
        t = "\n".join((pg.extract_text() or "") for pg in rd.pages[:2]); print(t[:1800])
    except Exception as e: print("ERR", u, e)
