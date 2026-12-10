"""A short plain-English report for every listed company, written once a day, so that no question ever needs a live AI call.
1. FACTS: built only from our own saved files (stocktable.json, ml.json, climbs.json). Every figure comes from there.
2. TEXT (optional): if a free API key is set in the repository secrets (REPORT_API_KEY), a model rewrites the facts as 4-6 short sentences for a beginner.
   The text is kept ONLY if every number in it is a number from the facts. Otherwise it is thrown away and the facts alone are shown. No key, no quota left or any error: facts only.
Free limits are respected: at most MAX_CALLS calls a day, one every few seconds, and the run stops at the first rate-limit answer.
data/reports/<SYMBOL>.json = {"d","facts":[...],"text":null|"..."}      Run after ml.py: python reports.py [--dry]"""
import json, os, re, sys, time, urllib.request, urllib.error

D = "data"
KEY = os.environ.get("REPORT_API_KEY", "")
PROVIDER = os.environ.get("REPORT_PROVIDER", "gemini")  # gemini | groq
MODEL = os.environ.get("REPORT_MODEL", "gemini-2.5-flash" if PROVIDER == "gemini" else "openai/gpt-oss-120b")
MAX_CALLS = int(os.environ.get("REPORT_MAX_CALLS", "120"))
DRY = "--dry" in sys.argv


def load(p):
    try:
        return json.load(open(p))
    except Exception:
        return {}


T = load(f"{D}/derived/stocktable.json")
ML = load(f"{D}/derived/ml.json")
CLIMB = load(f"{D}/derived/climbs.json")
rows, d = T.get("rows", {}), T.get("d", "")


def f(x, n=2):
    return f"{x:,.{n}f}"


def facts_of(s, r):
    out = [f"{s} is {r['name']}, a listed company in the {r['sec']} sector."]
    out.append(f"Last close Rs {f(r['c'])} on {r['d']}.")
    ret = [(k, r[k]) for k in ("r1m", "r3m", "r6m", "r1y", "r3y") if r.get(k) is not None]
    names = {"r1m": "1 month", "r3m": "3 months", "r6m": "6 months", "r1y": "1 year", "r3y": "3 years"}
    if ret:
        out.append("Price change (adjusted for bonus and right shares): " + ", ".join(f"{names[k]} {v:+.1f}%" for k, v in ret) + ".")
    if r.get("offhi") is not None:
        out.append(f"It is {abs(r['offhi']):.1f}% below its 52-week high and {r['offlo']:.1f}% above its 52-week low." if r['offlo'] > 0.05 else f"It is {abs(r['offhi']):.1f}% below its 52-week high and at its 52-week low.")
    if r.get("vola") is not None:
        out.append(f"Typical daily move over the past year is {r['vola']:.1f}%; its deepest fall from a peak was {abs(r['mdd']):.1f}%.")
    if r.get("eps") is not None:
        bits = [f"EPS Rs {f(r['eps'])}" + (f" (FY {r['fy']}, quarter {r['q']})" if r.get("fy") else "")]
        if r.get("pe") is not None and r["pe"] > 0:
            bits.append(f"P/E {r['pe']:.1f}")
        if r.get("pbv") is not None:
            bits.append(f"price to book {r['pbv']:.2f}")
        if r.get("roe") is not None:
            bits.append(f"ROE {r['roe']:.1f}%")
        out.append("Results: " + ", ".join(bits) + ".")
    if r.get("dtot") is not None:
        out.append(f"Dividend for FY {r['dfy']}: cash {f(r.get('dcash') or 0)}% and bonus {f(r.get('dbonus') or 0)}% of face value.")
    elif r.get("dold"):
        out.append(f"No dividend on record since FY {r['dold'][0]}.")
    if r.get("prom") is not None:
        out.append(f"Promoters hold {r['prom']:.1f}% and the public {r['pub']:.1f}%.")
    if r.get("conc") is not None:
        out.append(f"The 5 biggest broker positions equal about {r['conc']:.1f}% of the public shares (an estimate from the floorsheet).")
    m = ML.get("rows", {}).get(s, {})
    g = ML.get("groups", {}).get(str(m.get("g")))
    if g:
        out.append(f"It behaves like a group of {g['n']} companies that {g['say'].replace('Companies that ', '')}. Closest look-alikes: {', '.join(m.get('like', []))}.")
    if m.get("z") and m["z"][0] >= 3:
        out.append("Today's trading volume is unusual against its own last 60 days.")
    c = CLIMB.get("rows", {}).get(s)
    if c and c[4] and c[4] >= 3:
        out.append(f"Its biggest climb inside any 3-year stretch of its history was {c[4]:.1f} times (low {c[0]}, high {c[2]}, prices adjusted).")
    return out


def numbers(t):
    return {x.replace(",", "").rstrip(".") for x in re.findall(r"\d[\d,]*\.?\d*", t)}


GENERIC = {"10", "14", "20", "30", "50", "52", "70", "100", "200"}   # indicator settings and thresholds (RSI 30 and 70, 50 and 200 day averages, 52 weeks, face value 100), not claims about the company


def fact_number(n, vals):
    """A number in the text is fine when it is a number from the facts, or a fact rounded the way people round (21.5 shown as 22), or a standard indicator setting."""
    if n in GENERIC:
        return True
    try:
        x = float(n)
    except ValueError:
        return False
    tol = 0.5 if "." not in n else 0.5 * 10 ** (-len(n.split(".")[1]))
    return any(abs(x - v) <= tol + 1e-9 for v in vals)


def ask_model(prompt):
    if PROVIDER == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
        body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.2, "maxOutputTokens": 400}}
        req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": KEY, "User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"})
        j = json.load(urllib.request.urlopen(req, timeout=60))
        return j["candidates"][0]["content"]["parts"][0]["text"].strip()
    url = "https://api.groq.com/openai/v1/chat/completions"
    body = {"model": MODEL, "temperature": 0.2, "max_completion_tokens": 1500, "reasoning_effort": "low", "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": "Bearer " + KEY, "User-Agent": "Mozilla/5.0 (compatible; SanketFeed/1.0)"})
    j = json.load(urllib.request.urlopen(req, timeout=60))
    return j["choices"][0]["message"]["content"].strip()


PROMPT = """You explain one Nepal Stock Exchange company to a beginner investor. Use ONLY the facts below. Do not add any number, date or claim that is not in the facts. Do not tell the reader to buy or sell, and do not predict the price.
Write 4 to 6 short plain sentences: what kind of company it is, how the price has behaved, what the results and dividend say, and one thing a careful investor should check. Mention a fact about brokers only as an estimate.

FACTS:
{facts}
"""

os.makedirs(f"{D}/reports", exist_ok=True)
calls, stop, kept, dropped = 0, False, 0, 0
for s, r in sorted(rows.items()):
    if r.get("ty") != "Company share":
        continue
    facts = facts_of(s, r)
    p = f"{D}/reports/{s}.json"
    old = load(p)
    text = old.get("text") if old.get("d") == d else None  # today's text is kept if the job runs twice
    if not text and KEY and not DRY and not stop and calls < MAX_CALLS:
        try:
            calls += 1
            t = ask_model(PROMPT.format(facts="\n".join("- " + x for x in facts)))
            allowed = numbers(" ".join(facts))
            vals = []
            for a in allowed:
                try:
                    vals.append(float(a))
                except ValueError:
                    pass
            bad = [n for n in numbers(t) if n not in allowed and n not in {"1", "2", "3", "4", "5", "6"} and not fact_number(n, vals)]
            if bad and dropped < 6:
                print("  dropped", s, "numbers not in the facts:", bad[:6])
            if bad or len(t) < 80 or re.search(r"\b(should buy|must buy|will rise|will fall|guaranteed)\b", t, re.I):
                dropped += 1
            else:
                text, kept = t, kept + 1
            time.sleep(10 if PROVIDER == "groq" else 4)   # Groq's free tier allows about 8,000 tokens a minute
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "ignore")[:200].replace("\n", " ")
            except Exception:
                pass
            if e.code in (429, 403, 401):
                stop = True  # the free limit is reached, or the key is refused; stop for today, do not retry
            print("model error", s, e.code, body)
        except Exception as e:
            print("model error", s, type(e).__name__)
    if not DRY:
        json.dump({"d": d, "facts": facts, "text": text}, open(p, "w"), separators=(",", ":"))
    elif s in ("NFS", "NABIL"):
        print("\n".join(facts))
print(f"reports: {sum(1 for v in rows.values() if v.get('ty') == 'Company share')} companies, {calls} model calls, {kept} texts kept, {dropped} dropped by the number check{', stopped at the free limit' if stop else ''}")
