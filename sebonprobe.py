import re, requests
H = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}
for p in ["intermediaries/merchnat-bankers","intermediaries/depository-participants","intermediaries/asba-banks-fi","intermediaries/stock-brokers","intermediaries/fund-managers","intermediaries/stock-dealer","intermediaries/mutual-fund","mfs-approved","debenture-approved","fpo-approved","press-releases","circulars","quarterly-statistics","securities-registered"]:
    try:
        r = requests.get("https://sebon.gov.np/" + p, headers=H, timeout=40)
        h = re.sub(r"<script.*?</script>|<style.*?</style>", "", r.text, flags=re.S)
        trs = re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S | re.I)
        print(f"\n=== {p} {r.status_code} tr={len(trs)}")
        for tr in trs[:4]:
            print("  ", [re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",c)).strip()[:40] for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S|re.I)][:8], re.findall(r'href="([^"]+)"', tr)[:1])
        if len(trs) < 3:
            m = re.search(r"Merchant|Depository|Broker|Dealer|Fund", h); t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))
            i = t.find("Home", 800); print("  TEXT:", t[1500:2300])
    except Exception as e: print("ERR", p, e)
