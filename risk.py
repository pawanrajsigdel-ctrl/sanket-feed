"""Risk watch: reads free public feeds (earthquakes, Google News searches, Nepali news sites, Rastra Bank) and says which sectors and which stocks a story can move.
Writes data/risk/latest.json only when something new arrived. No database, no cost. Run: python risk.py"""
import hashlib, html, json, os, re, sys, time, datetime as dt
import xml.etree.ElementTree as ET
import requests, urllib3

urllib3.disable_warnings()
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0"}
NPT = dt.timezone(dt.timedelta(hours=5, minutes=45))
NOW = dt.datetime.now(dt.timezone.utc)
KEEP_DAYS, MAX_ITEMS = 7, 160

SYM = {}
try:
    SYM = json.load(open("data/derived/symbols.json"))
except Exception:
    pass

# ---- what a story can move -------------------------------------------------------------------------------------------------------------------------------------------
BANK = ["Commercial Banks", "Development Banks", "Finance", "Microfinance"]
ALL = ["All sectors"]
TOPICS = [  # (name, regex, sectors, severity 1-3, why)
    ("Earthquake", r"earthquake|quake|tremor|aftershock|भूकम्प|भुकम्प", ["Non Life Insurance", "Hydro Power", "Hotels And Tourism", "Commercial Banks"], 3, "Damage claims for insurers, plants and hotels near the epicentre, and loan risk for banks"),
    ("Flood, landslide", r"flood|landslide|inundat|debris flow|glacial lake|\bglof\b|cloudburst|avalanche|बाढी|पहिरो|हिमपहिरो", ["Hydro Power", "Non Life Insurance", "Hotels And Tourism"], 3, "Intake, tunnels and roads of hydropower plants can be hit; insurers pay claims; tourism routes close"),
    ("Hydropower and electricity", r"hydropower|hydro power|power plant|transmission line|\bnea\b|electricity export|power export|power purchase|\bppa\b|spill|जलविद्युत|विद्युत", ["Hydro Power"], 2, "Directly moves hydropower stocks"),
    ("Central bank and interest rates", r"rastra bank|\bnrb\b|monetary policy|interest rate|base rate|\bcrr\b|\bslr\b|liquidity|credit growth|loan (?:rate|ceiling)|deposit rate|राष्ट्र बैंक|ब्याजदर|मौद्रिक", BANK, 2, "Rates and bank rules change lending profit"),
    ("Merger and licence", r"merger|acquisition|licen[cs]e (?:cancel|suspend|revok)|fined|penalt|सम्मिलन|गाभिन", BANK + ["Life Insurance", "Non Life Insurance"], 2, "Mergers and penalties change share swap ratios and earnings"),
    ("Insurance", r"insurance (?:board|authority)|\bpremium\b|claim settlement|बीमा", ["Life Insurance", "Non Life Insurance"], 2, "Rules and claims change insurers' income"),
    ("Tourism and flights", r"tourist arrival|tourist season|tourism (?:sector|industry|board|income|revenue)|visitor arrivals?|airline|airport (?:closure|shut|operation)|international flights?|trekking (?:season|permit|ban)|hotel (?:occupancy|industry|association|booking)|everest season|पर्यटन|विमान", ["Hotels And Tourism"], 2, "Visitor numbers drive hotel income"),
    ("Cement, steel and trade", r"cement|steel|import duty|customs|border|blockade|fuel|petrol|diesel|india trade|transit|सिमेन्ट|नाका", ["Manufacturing And Processing", "Tradings"], 2, "Input cost, supply or trade rules change factory and trading profit"),
    ("Budget, tax, market rules", r"\bbudget\b|capital gains?|\btax\b|\bsebon\b|\bnepse\b|stock market|share market|margin (?:trading|lending)|securities board|बजेट|पुँजीगत लाभ|धितोपत्र|सेयर", ALL, 2, "Rules and taxes on shares and companies move the whole market"),
    ("Strike, unrest, politics", r"bandh|\bstrike|curfew|shutdown|no-confidence|government (?:collapse|change|formation)|ordinance|आन्दोलन|बन्द|हड्ताल", ALL, 2, "Unrest and political change reduce trading and confidence"),
    ("Remittance and foreign exchange", r"remittance|foreign employment|forex|exchange rate|rupee|reserve|रेमिट्यान्स|विदेशी मुद्रा", BANK, 2, "Money from abroad drives deposits and loans"),
    ("Farming, rain and drought", r"monsoon|drought|fertili[sz]er|paddy|crop|farmer|कृषि|मनसुन|खडेरी", ["Manufacturing And Processing", "Microfinance"], 1, "Farm income affects microfinance repayment and food companies"),
    ("Mutual funds and IPO", r"\bipo\b|public issue|right share|mutual fund|\bfpo\b|बोनस|हकप्रद", ["Mutual Fund", "Investment"], 1, "New issues and funds change demand for shares"),
]
SEC_LIST = ["Commercial Banks", "Development Banks", "Finance", "Microfinance", "Life Insurance", "Non Life Insurance", "Hydro Power", "Hotels And Tourism", "Manufacturing And Processing", "Tradings", "Investment", "Mutual Fund", "Others"]

# Hydropower areas: places and rivers a story may name, and the listed plants there (named only where the project site is certain)
AREAS = [
    ("Rasuwa, Langtang and upper Bhotekoshi", r"bhote ?ko?shi|bhotekosi|rasuwa|langtang|syaphrubesi|dhunche|timure|rasuwagadhi|chilime|sanjen|trishuli|nuwakot|रसुवा|त्रिशूली|भोटेकोशी", ["CHCL", "RHPL", "SJCL", "MKJC", "MMKJL", "TVCL"]),
    ("Sindhupalchok, Sunkoshi and Bhotekoshi", r"bhote ?ko?shi|bhotekosi|sindhupalchok|sindhupalchowk|barhabise|lamosangu|melamchi|helambu|sun ?ko?shi|balephi|सिन्धुपाल्चोक|सुनकोशी|भोटेकोशी", ["MBJC", "BHL"]),
    ("Dolakha and Tamakoshi", r"dolakha|tamakoshi|singati|charikot|khimti|दोलखा|तामाकोशी", ["UPPER", "SHEL", "HDHPC"]),
    ("Lamjung and Marsyangdi", r"lamjung|marsyangdi|besisahar|syange|dordi|khudi|nyadi|लमजुङ|मर्स्याङ्दी", ["DORDI", "USHL", "RADHI", "NYADI", "SKHL"]),
    ("Dhading, Ankhu and Gorkha", r"dhading|ankhu|gorkha|budhi ?gandaki|धादिङ|गोरखा", ["AKJCL"]),
    ("Myagdi, Parbat, Baglung and Kali Gandaki", r"myagdi|parbat|baglung|kali ?gandaki|modi khola|beni bazaar|म्याग्दी|पर्वत|बागलुङ|कालीगण्डकी", ["MEL", "UMHL", "GHL"]),
    ("Kaski and Madi", r"kaski|pokhara|madi khola|seti river|sikles|कास्की", ["SMHL", "SIKLES"]),
    ("Sankhuwasabha, Arun and Makalu", r"sankhuwasabha|arun river|barun|makalu|khandbari|संखुवासभा|अरुण", ["AHPC", "BARUN"]),
    ("Taplejung, Terhathum and Tamor", r"taplejung|tamor|kabeli|terhathum|panchthar|ताप्लेजुङ|तेह्रथुम|पाँचथर", ["AKPL", "TAMOR", "TPC", "PPCL"]),
    ("Ilam and Mai Khola", r"\bilam\b|mai khola|इलाम", ["SHPC", "SMH", "MKHL", "PMHPL"]),
    ("Solukhumbu and Solu", r"solukhumbu|\bsolu\b|okhaldhunga|सोलुखुम्बु|सोलु", ["MSHL", "USHEC"]),
    ("Darchula and Mahakali", r"darchula|mahakali|api himal|दार्चुला|महाकाली", ["API"]),
    ("Bajhang", r"bajhang|bajhang|बझाङ", ["BUNGAL"]),
]
STOP = set("limited ltd pvt private public company co corp corporation nepal nepali national international development bikas bank bittiya sanstha laghubitta hydropower hydro power energy urja jalvidhyut jalavidyut jal vidhyut bidyut project pariyojana himalayan himal mountain united upper lower mid middle sanima green investment insurance fund finance microfinance group holding holdings and the of khola river".split())


def name_tokens():
    """The distinctive part of each company name ('Nabil Bank Limited' -> 'nabil'); a company is named in a story when that part appears in it."""
    core = {}
    for s, v in SYM.items():
        words = [w for w in re.findall(r"[a-z]{3,}", (v.get("n") or "").lower()) if w not in STOP]
        c = " ".join(words)
        if len(c) >= 5:
            core[s] = c
    return core



# Nepali-script names of the biggest listed companies (stories in Nepali rarely write the English name). Only names whose spelling is common are listed; a story must also be about
# money, weather or rules (same gate as English names) so that place names and common words do not match by accident.
NE_NAMES = {
    "NABIL": ["नबिल"], "NICA": ["एनआईसी एशिया", "एनआइसी एसिया", "एनआईसी एसिया"], "NIMB": ["नेपाल इन्भेष्टमेन्ट मेगा", "नेपाल इन्भेस्टमेन्ट मेगा"], "GBIME": ["ग्लोबल आईएमई", "ग्लोबल आइएमई"],
    "SBL": ["सिद्धार्थ बैंक"], "EBL": ["एभरेष्ट बैंक", "एभरेस्ट बैंक"], "NBL": ["नेपाल बैंक"], "ADBL": ["कृषि विकास बैंक"], "HBL": ["हिमालयन बैंक"], "MBL": ["माछापुच्छ्रे बैंक", "माछापुछ्रे बैंक"],
    "KBL": ["कुमारी बैंक"], "LSL": ["लक्ष्मी सनराइज"], "PCBL": ["प्राइम कमर्सियल", "प्राइम बैंक"], "PRVU": ["प्रभु बैंक"], "SANIMA": ["सानिमा बैंक"], "CZBIL": ["सिटिजन्स बैंक", "सिटिजन बैंक"], "NMB": ["एनएमबी बैंक"],
    "CHCL": ["चिलिमे"], "UPPER": ["माथिल्लो तामाकोशी"], "HDHPC": ["हिमाल दोलखा"], "API": ["एपी पावर"], "BARUN": ["बरुण हाइड्रो", "बरुण जलविद्युत"], "RHPL": ["रसुवागढी हाइड्रो", "रसुवागढी जलविद्युत"],
    "RIDI": ["रिडी पावर"], "SJCL": ["सञ्जेन जलविद्युत", "सन्जेन जलविद्युत"], "BPCL": ["बुटवल पावर"], "NHPC": ["नेसनल हाइड्रो", "नेशनल हाइड्रो"], "MANDU": ["मण्डु हाइड्रो"], "NYADI": ["न्यादी हाइड्रो"],
    "DORDI": ["दोर्दी खोला"], "NLIC": ["नेपाल लाइफ"], "LICN": ["लाइफ इन्स्योरेन्स कर्पोरेशन"], "SALICO": ["सगरमाथा लुम्बिनी"], "NTC": ["नेपाल दूरसञ्चार", "नेपाल टेलिकम", "नेपाल दुरसञ्चार"],
    "SHIVM": ["शिवम सिमेन्ट"], "UNL": ["युनिलिभर नेपाल"], "HDL": ["हिमालयन डिस्टिलरी"], "SHL": ["सोल्टी होटल"], "TRH": ["तारागाउँ"], "NIFRA": ["नेपाल पूर्वाधार बैंक", "पूर्वाधार बैंक"],
}
NE_C = [(s, re.compile(r"(?<![\u0900-\u097F])(?:%s)(?:ले|को|का|की|मा|लाई|बाट|सँग)?(?![\u0900-\u097F])" % "|".join(re.escape(x) for x in names))) for s, names in NE_NAMES.items() if s in SYM]

TOK = name_tokens()
COMPILED = [(n, re.compile(r, re.I), sec, sev, why) for n, r, sec, sev, why in TOPICS]
AREA_C = [(n, re.compile(r, re.I), syms) for n, r, syms in AREAS]


NEPAL = re.compile(r"nepal|kathmandu|nepse|sebon|koshi|bagmati|gandaki|lumbini|karnali|sudurpashchim|madhesh|himalaya|everest|pokhara|biratnagar|birgunj|नेपाल|काठमाडौँ|काठमाडौं", re.I)
LOCAL_SRC = ("The Kathmandu Post", "Onlinekhabar English", "Onlinekhabar", "The Rising Nepal", "Nepal Rastra Bank")


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", s or ""))).strip()


def analyse(title, body=""):
    text = (title + " " + body)
    low = text.lower()
    topics, sectors, sev, why = [], {}, 0, []
    for n, rx, sec, sv, w in COMPILED:
        if rx.search(text):
            topics.append(n)
            sev = max(sev, sv)
            for s in sec:
                sectors.setdefault(s, w)
            why.append(w)
    biz = bool(topics)
    stocks = {}
    area_names = []
    for n, rx, syms in AREA_C:
        if rx.search(text) and ("Flood, landslide" in topics or "Earthquake" in topics):
            area_names.append(n)
            for s in syms:
                stocks.setdefault(s, "Plant in " + n)
    named = {s: c for s, c in TOK.items() if re.search(r"\b%s\b" % re.escape(c), low)}
    full = lambda s: " ".join(re.findall(r"[a-z]{2,}", (SYM[s].get("n") or "").lower())).replace(" limited", "").replace(" ltd", "").strip()
    for s, c in named.items():
        if any(c != c2 and c in c2 for c2 in named.values()):
            continue  # a longer name (for example 'nabil balanced') matched too, so this shorter one is not meant
        same = [x for x, c2 in named.items() if c2 == c]
        if len(same) > 1 and any(full(x) in low for x in same) and full(s) not in low:
            continue  # several companies share this name part ('NIC Asia Bank' and 'NIC Asia Laghubitta'): keep the one whose full name is written
        if not biz and full(s) not in low:
            continue  # a name that is also a common word (Everest, Gandaki) in a story that is not about money, weather or rules
        stocks[s] = "Named in the story"
        sev = max(sev, 2 if topics else 1)
        if SYM.get(s, {}).get("s"):
            sectors.setdefault(SYM[s]["s"], "A listed company in this sector is named")
    if biz:
        for sy, rx in NE_C:
            if sy not in stocks and rx.search(text):
                stocks[sy] = "Named in the story (Nepali)"
                sev = max(sev, 2)
                if SYM.get(sy, {}).get("s"):
                    sectors.setdefault(SYM[sy]["s"], "A listed company in this sector is named")
    for m in re.findall(r"\b([A-Z]{3,8})\b", text):
        if biz and m in SYM and m not in stocks and (len(m) >= 4 or re.search(r"share|stock|dividend|bonus|nepse|ipo", low)) and m not in ("NEPSE", "SEBON", "BANK", "NEPAL", "INDIA", "CHINA", "CRORE", "LAKH", "POWER", "NEWS", "TODAY", "PRICE"):
            stocks[m] = "Code named in the story"
    return topics, sectors, sev, stocks, area_names


def quakes():
    out = []
    start = (NOW - dt.timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    u = "https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&minlatitude=26&maxlatitude=31&minlongitude=79.5&maxlongitude=89&minmagnitude=3.5&orderby=time&limit=40&starttime=" + start
    try:
        j = requests.get(u, headers=H, timeout=30).json()
    except Exception as e:
        print("quakes failed", repr(e)); return out
    for f in j.get("features", []):
        p, g = f["properties"], f["geometry"]["coordinates"]
        mag = p.get("mag") or 0
        t = dt.datetime.fromtimestamp((p.get("time") or 0) / 1000, dt.timezone.utc)
        place = p.get("place") or ""
        in_nepal = bool(re.search(r"nepal", place, re.I)) or (26.3 <= g[1] <= 30.5 and 80 <= g[0] <= 88.3)
        if not in_nepal:
            continue
        topics, sectors, sev, stocks, areas = analyse("earthquake " + place)
        sev = 3 if mag >= 5.5 else 2 if mag >= 4.5 else 1
        if mag >= 5.5:
            sectors = {s: "A strong quake can hit every sector: damage, claims and loan risk" for s in SEC_LIST}
        elif mag < 4.5:
            sectors, stocks = {}, {}
        out.append({"id": f["id"], "kind": "quake", "t": "Magnitude %.1f earthquake: %s" % (mag, place), "src": "USGS", "d": t.astimezone(NPT).strftime("%Y-%m-%d %H:%M"), "u": p.get("url"), "mag": mag, "depth": round(g[2]), "lat": round(g[1], 2), "lon": round(g[0], 2), "sev": sev, "topics": ["Earthquake"], "sectors": [{"s": s, "why": w} for s, w in sectors.items()], "stocks": [{"s": s, "why": w} for s, w in stocks.items()], "area": ", ".join(areas)})
    return out


def rss(url, src, limit=40):
    try:
        r = requests.get(url, headers=H, timeout=30, verify=False)
        root = ET.fromstring(r.content)
    except Exception as e:
        print("rss failed", src, repr(e)); return []
    items = []
    for it in root.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        g = lambda n: next((c for c in it if c.tag.split("}")[-1] == n), None)
        t = g("title"); l = g("link"); d = next((x for x in (g("pubDate"), g("published"), g("updated")) if x is not None), None); b = next((x for x in (g("description"), g("summary")) if x is not None), None); so = g("source")
        link = (l.text or l.attrib.get("href") or "") if l is not None else ""
        try:
            when = __import__("email.utils").utils.parsedate_to_datetime(d.text) if d is not None and d.text and "," in d.text else dt.datetime.fromisoformat(d.text.replace("Z", "+00:00")) if d is not None and d.text else NOW
        except Exception:
            when = NOW
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        title = clean(t.text if t is not None else "")
        s = clean(so.text) if so is not None and so.text else src
        if s and s != src and title.endswith(" - " + s):
            title = title[: -len(s) - 3]
        items.append({"t": title, "u": link, "when": when, "src": s or src, "b": clean(b.text if b is not None else "")[:400]})
        if len(items) >= limit:
            break
    return items


GN = "https://news.google.com/rss/search?hl=en-NP&gl=NP&ceid=NP:en&q="
QUERIES = ["Nepal earthquake when:3d", "Nepal flood landslide when:3d", "Nepal hydropower when:3d", "Nepal Rastra Bank when:3d", "NEPSE share market when:3d", "Nepal budget tax capital gains when:7d",
           "Nepal insurance when:7d", "Nepal tourism hotel when:7d", "Nepal cement steel import when:7d", "Nepal electricity export India when:7d", "Nepal bandh strike protest when:3d",
           "Nepal remittance when:7d", "Nepal bank merger when:7d", "Nepal highway blocked landslide when:3d", "Bhotekoshi OR Rasuwa OR Melamchi OR Tamakoshi when:7d"]
FEEDS = [("https://kathmandupost.com/rss", "The Kathmandu Post"), ("https://english.onlinekhabar.com/feed", "Onlinekhabar English"), ("https://www.onlinekhabar.com/feed", "Onlinekhabar"),
         ("https://risingnepaldaily.com/rss", "The Rising Nepal"), ("https://www.nrb.org.np/rss", "Nepal Rastra Bank")]


def main():
    prev = {}
    try:
        prev = json.load(open("data/risk/latest.json"))
    except Exception:
        pass
    old = {i["id"]: i for i in prev.get("items", [])}
    cutoff = NOW - dt.timedelta(days=KEEP_DAYS)
    raw = []
    for q in QUERIES:
        raw += rss(GN + requests.utils.quote(q), "Google News"); time.sleep(0.7)
    for u, s in FEEDS:
        raw += rss(u, s); time.sleep(0.7)
    items, seen = [], set()
    for r in raw:
        if r["when"] < cutoff or not r["t"] or r["src"] in ("NEPSE Trading",) or re.search(r"foreign exchange rate|exchange rates", r["t"], re.I):
            continue
        key = re.sub(r"[^a-z0-9]+", "", r["t"].lower())[:70]
        if key in seen:
            continue
        seen.add(key)
        if r["src"] not in LOCAL_SRC and not NEPAL.search(r["t"] + " " + r["b"]):
            continue  # a foreign story that only mentions an earthquake or a flood somewhere else
        topics, sectors, sev, stocks, areas = analyse(r["t"], r["b"])
        if not topics and not stocks:
            continue
        age = (NOW - r["when"]).total_seconds() / 86400
        sev = max(1, (sev or 1) - (0 if age <= 2 else 1 if age <= 5 else 2))
        iid = hashlib.md5(key.encode()).hexdigest()[:12]
        items.append({"id": iid, "kind": "news", "t": r["t"], "src": r["src"], "d": r["when"].astimezone(NPT).strftime("%Y-%m-%d %H:%M"), "u": r["u"], "sev": sev or 1, "topics": topics,
                      "sectors": [{"s": s, "why": w} for s, w in sectors.items()], "stocks": [{"s": s, "why": w} for s, w in list(stocks.items())[:14]], "area": ", ".join(areas)})
    qs = quakes()
    allx = qs + items
    allx.sort(key=lambda x: (x["d"], x["sev"]), reverse=True)
    allx = allx[:MAX_ITEMS]
    new_ids = {i["id"] for i in allx} - set(old)
    for i in allx:
        i["new"] = i["id"] in new_ids and bool(prev)
    body = {"updated": NOW.astimezone(NPT).strftime("%Y-%m-%d %H:%M"), "count": len(allx), "items": allx}
    os.makedirs("data/risk", exist_ok=True)
    changed = {i["id"] for i in allx} != set(old)
    if changed or not prev:
        json.dump(body, open("data/risk/latest.json", "w"), ensure_ascii=False, separators=(",", ":"))
        print("risk: %d items (%d new), %d quakes" % (len(allx), len(new_ids), len(qs)))
        for i in allx[:12]:
            print("  [%d] %s | %s | %s | %s" % (i["sev"], i["d"], i["t"][:80], ",".join(s["s"] for s in i["sectors"][:3]), ",".join(s["s"] for s in i["stocks"][:6])))
    else:
        print("risk: nothing new (%d items)" % len(allx))


if __name__ == "__main__":
    main()
