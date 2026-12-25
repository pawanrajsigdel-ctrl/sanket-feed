"""Adds every finished day newer than a stock's saved history to its own file data/prices/<SYMBOL>.json.gz, from the daily files in data/day (which `feed.py daypatch` fills).
The chart pages read these per-stock files, so this is what makes a day appear on the charts. Rows are as traded: [date, open, high, low, close, change %, shares, turnover].
A day that is still being traded (today before 15:20 Nepal time) is never added."""
import gzip, json, os, datetime as dt

now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=5, minutes=45)
limit = now.date().isoformat() if now.hour * 60 + now.minute >= 15 * 60 + 20 else (now.date() - dt.timedelta(days=1)).isoformat()
rows_by = {}
for f in sorted(os.listdir("data/day")):
    if f.endswith(".json.gz") and len(f) == 15:
        for r in json.load(gzip.open("data/day/" + f, "rt")).get("rows", []):
            if r[0] <= limit:
                rows_by.setdefault(r[1], []).append(r)
added = files = 0
for sy, rs in rows_by.items():
    p = "data/prices/%s.json.gz" % "".join(ch if ch.isalnum() or ch in "_.-" else "_" for ch in sy)
    if not os.path.exists(p):
        continue
    try:
        d = json.load(gzip.open(p, "rt"))
    except Exception:
        continue
    have = d.get("rows") or []
    last = have[-1][0] if have else ""
    new = [[r[0], r[2], r[3], r[4], r[5], r[6], r[7], r[8]] for r in rs if r[0] > last]
    if not new:
        continue
    d["rows"] = have + sorted(new, key=lambda x: x[0])
    with gzip.open(p, "wt", encoding="utf-8", compresslevel=9) as g:
        json.dump(d, g, separators=(",", ":"))
    added += len(new); files += 1
print("lastdays: %d rows added to %d stock files (up to %s)" % (added, files, limit))
newest = max((r[0] for rs in rows_by.values() for r in rs), default="")
json.dump({"day": newest, "at": now.strftime("%Y-%m-%d %H:%M")}, open("data/day/final.json", "w"))   # the newest finished day: the Worker reads this to see whether the close has been saved
