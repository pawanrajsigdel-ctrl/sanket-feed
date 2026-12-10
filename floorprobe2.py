"""Probe 2: does the NEPSE all-market floorsheet endpoint take a past business date?"""
import json, os, traceback, time
from nepse import Nepse
n = Nepse(); n.setTLSVerification(False)
out = {"endpoints": {k: v for k, v in n.api_end_points.items() if "floor" in k}, "days": {}}
print(out["endpoints"], flush=True)
for d in ["", "2026-12-09", "2026-12-02", "2026-09-01", "2025-06-01", "2024-08-11", "2024-03-10", "2023-10-16", "2020-03-10", "2016-08-08"]:
    url = f"{n.api_end_points['floor_sheet']}?&size=20&sort=contractId,desc" + (f"&businessDate={d}" if d else "")
    try:
        r = n.requestPOSTAPI(url=url, payload_generator=n.getPOSTPayloadIDForFloorSheet)
        fs = (r or {}).get("floorsheets", {}); c = fs.get("content") or []
        out["days"][d or "latest"] = {"rows": len(c), "total": fs.get("totalElements"), "first": c[0] if c else None}
    except Exception: out["days"][d or "latest"] = {"err": traceback.format_exc()[-160:]}
    print(d or "latest", str(out["days"][d or "latest"])[:350], flush=True)
os.makedirs("data/off", exist_ok=True); json.dump(out, open("data/off/floorprobe2.json", "w"), indent=1, default=str)
