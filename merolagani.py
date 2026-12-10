"""Floorsheet of one past day from merolagani.com (its floorsheet page takes a date), used only to fill days that no open archive holds.
Gentle on the site: one request every 1.5 seconds, only for days that are missing, and a day is stored only when its totals match the price file (see pos.py repair)."""
import re, time, datetime as dt, requests
U = "https://merolagani.com/Floorsheet.aspx"
H = {"User-Agent": "Mozilla/5.0 (Sanket data check; techtara.com.np)"}
P = "ctl00$ContentPlaceHolder1$"
def _hidden(t): return {m[0]: m[1].replace("&amp;", "&") for m in re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', t)}
def _rows(t):
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
        c = [re.sub(r"<[^>]+>", "", x).strip().replace(",", "") for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(c) >= 8 and c[0].isdigit():
            try: out.append((c[2].upper(), int(c[3]), int(c[4]), float(c[5]), float(c[7]), c[1]))
            except Exception: pass
    return out
def fetch(day, pause=1.5, max_pages=400, limit=None):
    """-> (trades as (symbol, buyer, seller, qty, amount), pages read, total pages claimed)"""
    s = requests.Session(); s.headers.update(H)
    r = s.get(U, timeout=60); time.sleep(pause)
    d = dt.date.fromisoformat(day); data = _hidden(r.text); data[P + "txtFloorsheetDateFilter"] = d.strftime("%m/%d/%Y"); data["__EVENTTARGET"] = P + "lbtnSearchFloorsheet"
    r = s.post(U, data=data, timeout=90); trades = _rows(r.text); pages = 1; seen = {x[5] for x in trades}
    print("  page 1:", len(trades), "rows;", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text[r.text.find("PagerControl1_litRecords") - 50:][:400]))[:200], flush=True)
    m = re.search(r"Total Pages?:?\s*(\d+)|\[\s*Total Pages:?\s*(\d+)\s*\]", re.sub(r"<[^>]+>", " ", r.text)); total = int(next(g for g in m.groups() if g)) if m else None
    if not trades: return [], 0, total
    while pages < (total or max_pages) and pages < max_pages and (limit is None or pages < limit):
        time.sleep(pause); pages += 1
        data = _hidden(r.text); data[P + "txtFloorsheetDateFilter"] = d.strftime("%m/%d/%Y"); data[P + "PagerControl1$hdnCurrentPage"] = str(pages); data["__EVENTTARGET"] = P + "PagerControl1$btnPaging"
        r = s.post(U, data=data, timeout=90); more = _rows(r.text)
        new = [x for x in more if x[5] not in seen]
        if not new: print("  page", pages, "brought nothing new: stop", flush=True); break
        seen.update(x[5] for x in new); trades += new
        if pages % 10 == 0: print("  page", pages, "trades so far", len(trades), flush=True)
    return trades, pages, total
def stock_session():
    """One session with the form's hidden fields, reused for every stock-day (the page keeps no state between requests)."""
    s = requests.Session(); s.headers.update(H); r = s.get(U, timeout=60); return s, _hidden(r.text)
def fetch_stock(s, hid, symbol, day, pause=2.0, max_pages=12):
    """Floorsheet of ONE stock on ONE past day -> list of (symbol, buyer, seller, qty, amount, contract). Usually a single page."""
    d = dt.date.fromisoformat(day); data = dict(hid); data[P + "ASCompanyFilter$txtAutoSuggest"] = symbol; data[P + "ASCompanyFilter$hdnAutoSuggest"] = ""
    data[P + "txtFloorsheetDateFilter"] = d.strftime("%m/%d/%Y"); data["__EVENTTARGET"] = P + "lbtnSearchFloorsheet"
    r = s.post(U, data=data, timeout=90); tr = [x for x in _rows(r.text) if x[0] == symbol]; seen = {x[5] for x in tr}; pages = 1
    m = re.search(r"Total pages?:\s*(\d+)", r.text); total = int(m.group(1)) if m else 1
    while pages < min(total, max_pages):
        time.sleep(pause); pages += 1; data = _hidden(r.text); data.update({P + "ASCompanyFilter$txtAutoSuggest": symbol, P + "ASCompanyFilter$hdnAutoSuggest": ""})
        data[P + "txtFloorsheetDateFilter"] = d.strftime("%m/%d/%Y"); data[P + "PagerControl1$hdnCurrentPage"] = str(pages); data["__EVENTTARGET"] = P + "PagerControl1$btnPaging"
        r = s.post(U, data=data, timeout=90); new = [x for x in _rows(r.text) if x[0] == symbol and x[5] not in seen]
        if not new: break
        seen.update(x[5] for x in new); tr += new
    return tr
if __name__ == "__main__":
    import sys, json, gzip, glob, collections, os
    qty = {}
    for p in sorted(glob.glob("data/day/*.json.gz")):
        for r in json.load(gzip.open(p, "rt"))["rows"]: qty.setdefault(r[0], {})[r[1]] = float(r[7] or 0)
    for day in sys.argv[1:]:
        t0 = time.time(); tr, pages, total = fetch(day, limit=int(os.environ.get('PAGELIMIT', '0')) or None); aq = collections.defaultdict(float)
        for x in tr: aq[x[0]] += x[3]
        pq = qty.get(day) or {}; k = [s for s, v in pq.items() if v]; ok = sum(1 for s in k if abs(aq.get(s, 0) / pq[s] - 1) < 0.01)
        print(day, "trades", len(tr), "pages", pages, "of", total, "stocks matching price file: %d of %d" % (ok, len(k)), "%.0fs" % (time.time() - t0), flush=True)
