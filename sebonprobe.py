"""Probe 2: key SEBON documents per company."""
import io, sys, requests
H = {"User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"}
from pypdf import PdfReader
U = {
 "annual-status-tail": ("uploads/2026/08/26/nAaXO2pZdTJ4sAA45GYcwCsnMmECqVebEdgP09gE.pdf", [4, 5, 6], 1800),
 "ipo-stage": ("uploads/2026/12/18/Pnw9xS0TrpwvsnyZ17yzR6x2ETWsGnqPZSXn9S8q.pdf", [0, 1], 2600),
 "ipo-applications": ("uploads/2026/12/18/8OWNdvgZW6Oeepz3EHy8NbuYNlsTqE98GO9HUypq.pdf", [0], 2200),
 "right-approved-latest": ("uploads/2026/12/17/V1xLUJPlg9KxsVDcluUvKtruoSsYwi6G1rlYS9hd.pdf", [0, 1], 2600),
 "bonus-latest": ("uploads/2026/10/28/kGWLnShIn6Ff6fUmHIEZjui6AY4kFebipwIs25MF.pdf", [0], 1800),
 "ipo-approved-83-84": ("uploads/2026/11/20/9TnyYPBMr621Upwn2zmWyvoV3jJmEHZQkOR42014.pdf", [0], 2200),
}
for k, (u, pgs, n) in U.items():
    try:
        r = requests.get("https://sebon.gov.np/" + u, headers=H, timeout=60); rd = PdfReader(io.BytesIO(r.content))
        print(f"\n=== {k} {r.status_code} pages={len(rd.pages)}")
        for i in pgs:
            if i < len(rd.pages): print(f"--- p{i+1}"); print((rd.pages[i].extract_text() or "")[:n])
    except Exception as e: print("ERR", k, e)
try:
    import openpyxl
    r = requests.get("https://sebon.gov.np/uploads/2026/08/10/P3DSIKLqFfUHYKojII7fi71zq95uRmVTnHZnTXHQ.xlsx", headers=H, timeout=60)
    wb = openpyxl.load_workbook(io.BytesIO(r.content), data_only=True); print("\n=== XLSX", r.status_code, wb.sheetnames)
    for ws in wb.worksheets[:3]:
        print("--", ws.title, ws.max_row, ws.max_column)
        for row in list(ws.iter_rows(values_only=True))[:9]: print([str(c)[:22] for c in row if c is not None][:14])
except Exception as e: print("XLSX ERR", e)
