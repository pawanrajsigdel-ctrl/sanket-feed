"""Probe 4: Merolagani floorsheet filtered to one stock on one past day: which form values make the company filter work?"""
import re, json, requests, datetime as dt, time, os
from merolagani import U, H, P, _hidden, _rows
s = requests.Session(); s.headers.update(H)
r = s.get(U, timeout=60); hid = _hidden(r.text)
print([k for k in hid if "AutoSuggest" in k or "Company" in k], flush=True)
print(re.findall(r'<input[^>]*AutoSuggest[^>]*>', r.text)[:4], flush=True)
tests = {"A": {P + "ASCompanyFilter$txtAutoSuggest": "MEHL", P + "ASCompanyFilter$hdnAutoSuggest": "MEHL"},
         "B": {P + "ASCompanyFilter$txtAutoSuggest": "MEHL", P + "ASCompanyFilter$hdnAutoSuggest": ""},
         "C": {P + "ASCompanyFilter$txtAutoSuggest": "Manakamana Engineering Hydropower Ltd. (MEHL)", P + "ASCompanyFilter$hdnAutoSuggest": "MEHL"}}
out = {}
for k, v in tests.items():
    data = dict(hid); data.update(v); data[P + "txtFloorsheetDateFilter"] = "03/10/2024"; data["__EVENTTARGET"] = P + "lbtnSearchFloorsheet"
    q = s.post(U, data=data, timeout=90); tr = _rows(q.text)
    out[k] = {"rows": len(tr), "symbols": sorted({x[0] for x in tr})[:5], "qty": sum(x[3] for x in tr), "info": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", q.text[q.text.find("Showing") : q.text.find("Showing") + 120]))}
    print(k, out[k], flush=True); time.sleep(2)
os.makedirs("data/off", exist_ok=True); json.dump(out, open("data/off/floorprobe2.json", "w"), indent=1)
