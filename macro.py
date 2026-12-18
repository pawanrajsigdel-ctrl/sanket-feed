"""Everyday economy numbers for Sanket, read from public pages and kept as dated files in data/macro/.
python macro.py probe   prints what each source returns (nothing stored)"""
import json, os, re, sys, requests
UA = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}
def probe():
    import datetime as dt
    d = dt.date.today(); f = (d - dt.timedelta(days=6)).isoformat(); t = d.isoformat()
    for name, u in [("nrb_forex_api", "https://www.nrb.org.np/api/forex/v1/rates?page=1&per_page=5&from=%s&to=%s" % (f, t)),
                    ("nrb_forex_alt", "https://www.nrb.gov.np/api/forex/v1/rates?page=1&per_page=5&from=%s&to=%s" % (f, t)),
                    ("fenegosida", "https://fenegosida.org/"), ("fenegosida_rate", "https://fenegosida.org/rate-history.php"),
                    ("nrb_macro_cat", "https://www.nrb.org.np/category/current-macroeconomic-situation/current-macroeconomic-situation-engl/"),
                    ("ss_gold", "https://www.sharesansar.com/gold-silver")]:
        try:
            r = requests.get(u, headers=UA, timeout=30); b = r.text
            print("=====", name, r.status_code, len(b)); print(re.sub(r"\s+", " ", re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", " ", b))[:1800] if "html" in r.headers.get("content-type", "") else b[:1800])
        except Exception as e: print("=====", name, "ERR", str(e)[:150])
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "probe": probe()
