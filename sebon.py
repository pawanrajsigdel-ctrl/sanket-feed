"""SEBON annual-report submission status of listed companies -> data/sebon/filing.json.
Source: the Listed Companies Supervision section of sebon.gov.np (a PDF the regulator publishes). Only rows whose symbol is a listed symbol we know are kept."""
import io, json, os, re, sys, requests
from pypdf import PdfReader
H = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}
B = "https://sebon.gov.np"
PAGE = B + "/enforcements/listed-companies-supervision"
ROW = re.compile(r"^\s*(\d+)\s+(.+?)\s*(\d{4}[-.]\d{2}[-.]\d{2})?\s*(On time Submission|Late Submission|Not Submitted)\s*$")
def find_pdf():
    html = requests.get(PAGE, headers=H, timeout=60).text
    best = None
    for m in re.finditer(r'<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', html, re.S | re.I):
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip()
        if re.search(r"annual report submission status of listed", t, re.I):
            u = m.group(1); u = u if u.startswith("http") else B + u
            fy = re.search(r"(\d{4}/\d{2})", t); best = best or (u, t, fy.group(1) if fy else "")
    return best
def main():
    f = find_pdf()
    if not f: print("no annual report status link found"); return 1
    url, title, fy = f; print("pdf", url, title)
    rd = PdfReader(io.BytesIO(requests.get(url, headers=H, timeout=90).content))
    syms = json.load(open("data/derived/symbols.json"))
    byname = {re.sub(r"[^a-z]", "", (v.get("n") or "").lower()): k for k, v in syms.items() if v.get("n")}
    rows, skipped, total = {}, [], 0
    for pg in rd.pages:
        for ln in (pg.extract_text() or "").splitlines():
            m = ROW.match(ln)
            if not m: continue
            total += 1
            body, date, st = m.group(2).strip(), (m.group(3) or "").replace(".", "-"), m.group(4)
            toks = body.split(); sym = None
            if toks and re.fullmatch(r"[A-Z][A-Z0-9]{1,9}", toks[-1]) and toks[-1] in syms: sym = toks[-1]; name = " ".join(toks[:-1])
            else:
                name = body; sym = byname.get(re.sub(r"[^a-z]", "", body.lower()))
            if not sym: skipped.append(body[:60]); continue
            rows[sym] = {"n": name, "d": date, "s": {"On time Submission": "ontime", "Late Submission": "late", "Not Submitted": "none"}[st]}
    out = {"updated": __import__("datetime").datetime.utcnow().strftime("%Y-%m-%d"), "fy": fy, "title": title, "url": url, "total": total, "rows": rows, "skipped": skipped}
    os.makedirs("data/sebon", exist_ok=True)
    if total < 150: print("too few rows, not saving", total); return 1
    json.dump(out, open("data/sebon/filing.json", "w"), ensure_ascii=False, separators=(",", ":"))
    from collections import Counter
    print("rows", total, "kept", len(rows), Counter(v["s"] for v in rows.values()), "skipped", len(skipped), skipped[:12])
    return 0
sys.exit(main())
