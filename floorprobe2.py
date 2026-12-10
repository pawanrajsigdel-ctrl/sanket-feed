"""Probe 2: ask the NEPSE API itself (through the library) for the floorsheet of one stock on a past business date."""
import json, os, traceback, time, datetime as dt
from nepse import Nepse
out = {"days": {}}
def mk():
    n = Nepse(); n.setTLSVerification(False); return n
n = mk()
for step, fn in [("securities", lambda: len(n.getSecurityIDKeyMap())), ("today_nabil", lambda: len(n.getFloorSheetOf("NABIL")))]:
    try: out[step] = fn()
    except Exception: out[step] = traceback.format_exc()[-700:]
    print(step, out[step], flush=True)
for d in ["2026-12-09", "2026-12-02", "2026-09-01", "2025-06-01", "2024-08-11", "2024-03-10", "2023-10-16", "2020-03-10", "2016-08-08"]:
    for attempt in range(2):
        try:
            r = n.getFloorSheetOf("NABIL", d); out["days"][d] = [len(r), (r[0] if r else None)]; break
        except Exception: out["days"][d] = ["err", traceback.format_exc()[-300:]]; time.sleep(3)
    print(d, str(out["days"][d])[:300], flush=True)
os.makedirs("data/off", exist_ok=True); json.dump(out, open("data/off/floorprobe2.json", "w"), indent=1, default=str)
