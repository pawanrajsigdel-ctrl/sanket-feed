"""Headlines from Nepali and English business news feeds: title, link, source and date only (no article text or pictures), so every item sends the reader to the publisher.
 data/heads/headlines.json = {"updated": iso, "items": [{"t","u","s","d","c"}]}   mode 'probe' prints what each feed returns."""
import sys, re, json, os, datetime as dt, email.utils, xml.etree.ElementTree as ET
import requests
H = {"User-Agent": "Mozilla/5.0 (compatible; SanketBot/1.0; +https://techtara.com.np/nepse)"}
# (name, url, general): general feeds cover all news, so only items that look like money, markets or business are kept from them.
FEEDS = [
  ("Arthasansar", "https://arthasansar.com/feed", False), ("Arthasarokar", "https://arthasarokar.com/feed", False), ("Bizmandu", "https://bizmandu.com/feed", False),
  ("The Kathmandu Post", "https://kathmandupost.com/rss", True), ("Onlinekhabar English", "https://english.onlinekhabar.com/feed", True), ("The Rising Nepal", "https://risingnepaldaily.com/rss", True),
  ("Khabarhub English", "https://english.khabarhub.com/feed", True), ("NepalNews", "https://english.nepalnews.com/feed/", True),
]
KEY = re.compile(r"nepse|share|stock|bank|nrb|rastra|economy|economic|business|market|finance|financial|trade|budget|tax|revenue|loan|interest|insurance|hydropower|investment|investor|ipo|dividend|remittance|inflation|gold|dollar|import|export|fuel|price|सेयर|नेप्से|बैंक|अर्थ|बजार|लगानी|ब्याज|बीमा|कर |राजस्व|मुद्रा|सुन|विप्रेषण|व्यापार|कर्जा|जलविद्युत", re.I)
def fetch(name, u, general=False):
    r = requests.get(u, headers=H, timeout=25); r.raise_for_status()
    root = ET.fromstring(re.sub(rb"^\s+", b"", r.content)); out = []
    for it in root.iter("item"):
        g = lambda k: (it.findtext(k) or "").strip()
        t, l, p = g("title"), g("link"), g("pubDate")
        try: d = email.utils.parsedate_to_datetime(p).astimezone(dt.timezone.utc).isoformat()
        except Exception: d = ""
        if general and not KEY.search(t + " " + " ".join(c.text or "" for c in it.findall("category"))): continue
        if t and l.startswith("http"): out.append({"t": re.sub(r"\s+", " ", t)[:220], "u": l, "s": name, "d": d, "c": [c.text for c in it.findall("category") if c.text][:3]})
    return out
def main(mode):
    items = []
    for n, u, gen in FEEDS:
        try:
            x = fetch(n, u, gen); print("OK", n, len(x), x[0]["d"] if x else "", (x[0]["t"] if x else "")[:70])
            items += x
        except Exception as e: print("FAIL", n, str(e)[:110])
    if mode == "probe": return
    if len(items) < 15: print("too few, old file kept"); return
    seen = set(); out = []
    for i in sorted(items, key=lambda i: i["d"], reverse=True):
        if i["u"] in seen: continue
        seen.add(i["u"]); out.append(i)
    os.makedirs("data/heads", exist_ok=True)
    json.dump({"updated": dt.datetime.now(dt.timezone.utc).isoformat(), "items": out[:300]}, open("data/heads/headlines.json", "w"), ensure_ascii=False, separators=(",", ":"))
    print("saved", len(out[:300]))
if __name__ == "__main__": main(sys.argv[1] if len(sys.argv) > 1 else "")
