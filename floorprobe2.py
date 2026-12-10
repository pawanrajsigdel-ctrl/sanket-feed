"""Probe 2: ask the NEPSE API itself (through the library) for the floorsheet of one stock on a past business date."""
import json, inspect, os, datetime as dt
from nepse import Nepse
n = Nepse(); n.setTLSVerification(False)
out = {"source": inspect.getsource(n.getFloorSheetOf)[:2500]}
print(out["source"])
res = {}
for d in ["2026-12-02", "2026-09-01", "2026-03-01", "2025-06-01", "2024-08-11", "2024-03-10", "2023-10-16", "2020-03-10", "2016-08-08"]:
    try:
        r = n.getFloorSheetOf("NABIL", d)
        res[d] = [len(r) if hasattr(r, "__len__") else "?", (r[0] if r else None)]
    except Exception as e: res[d] = ["err", repr(e)[:200]]
    print(d, str(res[d])[:300], flush=True)
out["days"] = res
os.makedirs("data/off", exist_ok=True); json.dump(out, open("data/off/floorprobe2.json", "w"), indent=1, default=str)
