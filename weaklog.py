"""Turns copied reports into saved weak questions (tests/weak.json). Reads the text given in the REPORTS environment variable:
every line that starts with 'Question:' is one question. A short note can follow after ' || '. No database; the file is in this repository."""
import json, os, re, datetime

P = "tests/weak.json"
cur = json.load(open(P)) if os.path.exists(P) else []
have = {x["q"].lower() for x in cur}
added = 0
for line in os.environ.get("REPORTS", "").splitlines():
    m = re.match(r"\s*Question:\s*(.+)$", line)
    if not m:
        continue
    q, _, note = m.group(1).partition(" || ")
    q = q.strip()
    if q and q.lower() not in have:
        cur.append({"q": q, "note": note.strip(), "added": datetime.date.today().isoformat()})
        have.add(q.lower())
        added += 1
json.dump(cur, open(P, "w"), indent=0, ensure_ascii=False)
print("added", added, "total", len(cur))
