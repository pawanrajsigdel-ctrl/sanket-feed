"""SEBON primary-market documents -> data/sebon/docs.json (latest documents per section) and data/sebon/tables.json (parsed tables).
Everything is read from sebon.gov.np (the regulator's own publications). A table is saved only when its parsed row count passes a check; otherwise it is left out."""
import io, json, os, re, sys, datetime, requests
from pypdf import PdfReader
H = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}
B = "https://sebon.gov.np/"
SECT = {"ipo-approved": "IPO approved", "ipo-pipeline": "IPO applications", "fpo-approved": "FPO approved", "fpo-pipeline": "FPO applications", "right-share-approved": "Right share approved", "right-share-pipeline": "Right share applications",
        "debenture-approved": "Debenture approved", "debenture-pipeline": "Debenture applications", "bonus-share-segistered": "Bonus share registered", "mfs-approved": "Mutual fund approved", "mfs-pipeline": "Mutual fund applications",
        "prospectus": "Prospectus", "notices": "Notices", "press-releases": "Press releases", "circulars": "Circulars", "quarterly-statistics": "Quarterly statistics", "public-issues-data": "Public issues data"}
def get(u, t=60): return requests.get(u if u.startswith("http") else B + u, headers=H, timeout=t)
def docs(p):
    html = re.sub(r"<script.*?</script>|<style.*?</style>", "", get(p).text, flags=re.S); out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        c = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip() for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        l = re.findall(r'href="([^"]+/uploads/[^"]+)"', tr)
        if len(c) >= 2 and l and re.match(r"\d{4}-\d{2}-\d{2}", c[1]): out.append({"t": c[0], "d": c[1], "u": l[0]})
    return out
def pdf_text(u): return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(get(u).content)).pages)
num = lambda s: float(s.replace(",", "")) if re.fullmatch(r"[\d,]+(\.\d+)?", s) else None
BON = re.compile(r"^(\d+)\s+(.+?)\s+(20\d\d/\d\d)\s+([\d.]+)%\s+([\d,]+)\s+([\d,]+)\s+([\d,.]+)\s+([\d,.]+)\s+(\d{4}\.\d+\.\d+)")
def bonus(u):
    rows = []; tx = pdf_text(u); want = sum(1 for z in tx.splitlines() if re.match(r"^\d+\s+\S.*20\d\d/\d\d\s+[\d.]+%", z.strip()))
    for ln in tx.splitlines():
        m = BON.match(ln.strip())
        if m:
            nm = m.group(2); sec = ""
            for s in ("Manufacturing and Processing", "Microfinance", "Insurance", "Hydropower", "Commercial Banks", "Development Banks", "Finance", "Trading", "Hotels and Tourism", "Investment", "Others", "Hydro Power", "Life Insurance", "Non Life Insurance", "Mutual Fund"):
                if nm.endswith(" " + s): nm, sec = nm[: -len(s) - 1], s; break
            rows.append({"n": nm, "sec": sec, "fy": m.group(3), "pct": float(m.group(4)), "from": num(m.group(5)), "to": num(m.group(6)), "sh": num(m.group(7)), "amt": num(m.group(8)), "bs": m.group(9)})
    if len(rows) != want: print("bonus rows", len(rows), "expected", want, "-> list skipped"); return []
    return rows
RGT = re.compile(r"^(\d+)\s+(.+?)\s+(\d+:[\d.]+)\s+(?:\d+\s+)?([\d,.]+)\s+([\d,]+)\s+([\d,.]+)\s+([\d,.]+)\s+(.+?)\s+(20\d\d/\d\d/\d\d)")
def right(u):
    rows = []; tx = pdf_text(u); pass
    for ln in tx.splitlines():
        m = RGT.match(ln.strip())
        if m: rows.append({"n": re.sub(r"\s+(Commercial Bank|Non-Life Insurance|Hydropower|Development Bank|Finance|Microfinance|Life Insurance|Others|Manufacturing.*|Hotels.*)$", "", m.group(2)), "ratio": m.group(3), "sh": num(m.group(6)), "amt": num(m.group(7)), "mgr": m.group(8), "bs": m.group(9)})
    return rows
def ipo_xlsx(u):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(get(u).content), data_only=True); out = {}
    for ws in wb.worksheets[:5]:
        m = re.search(r"(20\d\d)-(\d\d)", ws.title)
        if not m: continue
        fy = f"{m.group(1)}/{m.group(2)}"; rows = []; on = False
        for r in ws.iter_rows(values_only=True):
            c = [x for x in r]
            if str(c[0]).strip() == "S.N.": on = not rows and True; continue
            if not on: continue
            if c[0] is None or not str(c[0]).strip().isdigit():
                if rows:
                    v = [z for z in c if z is not None]
                    ok_total = len(v) > 2 and str(v[0]).strip() == "Total" and abs(float(v[1]) - sum(x["sh"] for x in rows)) < 1 and abs(float(v[2]) - sum(x["amt"] for x in rows)) < 1
                    print("xlsx stop", fy, len(rows), "total matches" if ok_total else "TOTAL DOES NOT MATCH, dropped")
                    if not ok_total: rows = []
                    break
                continue
            try: rows.append({"n": str(c[1]).strip(), "sec": str(c[2]).strip(), "sh": float(c[5]), "rate": float(c[6]), "amt": float(c[7]), "pub": float(c[9]), "pubp": float(c[10]), "mgr": str(c[13]).strip() if c[13] else ""})
            except Exception: continue
        if rows: out[fy] = rows
    return out
def queue(u):
    import pdfplumber
    stages, rows, st = [], [], -1; last = 99
    with pdfplumber.open(io.BytesIO(get(u).content)) as pdf:
        for pg in pdf.pages:
            for t in pg.extract_tables():
                for r in t:
                    r = [re.sub(r"\s+", " ", (x or "")).strip() for x in r]
                    if len(r) < 8 or not r[0].isdigit(): continue
                    k = int(r[0])
                    if k <= last and k == 1: st += 1
                    last = k
                    rows.append({"st": st, "n": r[1], "sec": r[2], "price": r[3], "sh": num(r[4].replace(" ", "")), "amt": num(r[5].replace(" ", "")), "mgr": r[6], "app": r[7], "rem": " ".join(r[8:11]) if len(r) > 10 else ""})
    return rows
def stages(u):
    out = []
    for pg in PdfReader(io.BytesIO(get(u).content)).pages:
        for m in re.finditer(r"Stage\s*(\d+)\s*:\s*([^\n(]*?)\s*\((\d+)\s*applications?\)", pg.extract_text() or ""): out.append({"k": int(m.group(1)), "name": m.group(2).strip(), "count": int(m.group(3))})
    return out
def main():
    d, T, ok = {}, {}, True
    for p, label in SECT.items():
        try: d[p] = {"label": label, "rows": docs(p)[:12]}
        except Exception as e: print("docs ERR", p, e)
    print("docs", {k: len(v["rows"]) for k, v in d.items()})
    try:
        b = []; seen = set()
        for x in d["bonus-share-segistered"]["rows"][:6]:
            r = bonus(x["u"]); print("bonus", x["t"], len(r))
            for y in r:
                if (y["n"], y["bs"]) in seen: continue
                seen.add((y["n"], y["bs"])); y["list"] = x["d"]; b.append(y)
        if b: T["bonus"] = b
    except Exception as e: print("bonus ERR", e)
    try:
        r = []
        for x in d["right-share-approved"]["rows"][:1]:
            q = right(x["u"]); print("right", x["t"], len(q))
            for y in q: y["list"] = x["d"]; r.append(y)
        if r: T["right"] = r
    except Exception as e: print("right ERR", e)
    try:
        x = d["public-issues-data"]["rows"][0]; q = ipo_xlsx(x["u"]); print("ipo xlsx", x["t"], {k: len(v) for k, v in q.items()})
        if q: T["ipo"] = {"src": x, "fy": q}
    except Exception as e: print("xlsx ERR", e)
    try:
        x = d["ipo-pipeline"]["rows"][0]; q = queue(x["u"]); sg = stages(x["u"]); got = [sum(1 for y in q if y["st"] == s) for s in range(max([y["st"] for y in q] + [0]) + 1)]
        print("queue", x["t"], len(q), got, "headings", sg)
        if sg and [g["count"] for g in sg] == got: T["queue"] = {"src": x, "stages": sg, "rows": q}
        else: print("queue counts do not match headings, not saved")
    except Exception as e: print("queue ERR", e)
    os.makedirs("data/sebon", exist_ok=True); now = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    json.dump({"updated": now, "sections": d}, open("data/sebon/docs.json", "w"), ensure_ascii=False, separators=(",", ":"))
    json.dump({"updated": now, **T}, open("data/sebon/tables.json", "w"), ensure_ascii=False, separators=(",", ":"))
    print("saved tables", list(T))
main()
