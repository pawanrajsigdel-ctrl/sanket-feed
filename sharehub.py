"""Sharehub Nepal's floorsheet for one stock on one past day (its own site calls this address; it takes a date and a symbol).
Rows carry a unique contractId, so a page read twice cannot be counted twice. One request per call; the caller sets the pace."""
import time, requests
U = "https://sharehubnepal.com/live/api/v2/floorsheet"
H = {"User-Agent": "Mozilla/5.0 (Sanket data check; techtara.com.np)", "Accept": "application/json", "Referer": "https://sharehubnepal.com/nepse/floorsheet"}

def fetch_stock(s, symbol, day, size=500, max_pages=60, pause=2.0):
    """-> trades as (symbol, buyer, seller, qty, amount, contractId), or [] when the site has none for that day"""
    seen, out = set(), []
    for page in range(1, max_pages + 1):
        r = s.get(U, params={"Size": size, "Page": page, "Symbol": symbol, "Date": day}, headers=H, timeout=60)
        r.raise_for_status()
        j = r.json(); d = j.get("data") or []
        d = d.get("content", []) if isinstance(d, dict) else d
        new = 0
        for x in d:
            cid = x.get("contractId")
            if cid in seen or (x.get("symbol") or "").upper() != symbol or not str(x.get("businessDate", "")).startswith(day): continue
            seen.add(cid); new += 1
            try: out.append((symbol, int(x["buyerMemberId"]), int(x["sellerMemberId"]), float(x["contractQuantity"]), float(x["contractAmount"]), str(cid)))
            except Exception: pass
        if not d or new == 0: break
        time.sleep(pause)
    return out
