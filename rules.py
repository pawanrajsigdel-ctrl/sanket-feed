"""Rules library: collects the acts, regulations, bylaws, directives, guidelines, circulars and policies published by SEBON and the Nepal Rastra Bank, reads the text out of each PDF
and saves it in small pieces the website can search (data/rules). Resumable: documents already saved are skipped, at most NP_RULES_MAX new ones are read per run.
Run: python rules.py"""
import collections, gzip, hashlib, io, json, math, os, re, sys, time, urllib.parse as up
import requests, urllib3

urllib3.disable_warnings()
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0"}
T0 = time.time()
BUDGET = int(os.environ.get("NP_RULES_SECS", "1100"))
READ_SECS = int(os.environ.get("NP_READ_SECS", "4500"))
MAX_NEW = int(os.environ.get("NP_RULES_MAX", "140"))
OUT = "data/rules"
os.makedirs(OUT + "/t", exist_ok=True)


READING = False


def get(u, binary=False, tries=2):
    if time.time() - T0 > (BUDGET if not READING else 99999):
        return None
    for i in range(tries):
        try:
            r = requests.get(u, headers=H, timeout=(10, 30), verify=False)
            if r.status_code == 200:
                return r.content if binary else r.text
            if r.status_code in (404, 410):
                return None
        except Exception:
            pass
        time.sleep(1.5 * (i + 1))
    return None


def txt(s):
    import html
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", s or ""))).strip()


def date_of(url):
    m = re.search(r"/uploads/(20\d\d)/(\d\d)(?:/(\d\d))?/", url)
    return "-".join(x for x in m.groups() if x) if m else ""


DOCS = {}  # pdf url -> meta


def add(src, kind, title, pdf, page, lang=""):
    pdf = pdf.split("#")[0]
    if not pdf.lower().endswith(".pdf") or pdf in DOCS:
        return
    DOCS[pdf] = {"src": src, "kind": kind, "title": title.strip() or os.path.basename(pdf), "pdf": pdf, "page": page, "date": date_of(pdf), "lang": lang}


# ---- SEBON: tables with paging ---------------------------------------------------------------------------------------------------------------------------------------------
SEBON = [("acts", "Act"), ("regulations", "Regulation"), ("bylaws", "Bylaw"), ("guidelines", "Guideline"), ("circulars", "Circular"), ("compiled-laws", "Compiled law"), ("enforcement-actions", "Enforcement action"), ("notices", "Notice"), ("press-releases", "Press release"), ("directives", "Directive")]


def crawl_sebon():
    for sec, kind in SEBON:
        seen = set()
        for n in range(1, 45):
            print("sebon", sec, n, len(DOCS), flush=True)
            u = "https://www.sebon.gov.np/%s%s" % (sec, "" if n == 1 else "?page=%d" % n)
            t = get(u)
            if not t:
                break
            found = 0
            for row in re.findall(r"(?s)<tr[^>]*>(.*?)</tr>", t):
                tds = re.findall(r"(?s)<td[^>]*>(.*?)</td>", row)
                if not tds:
                    continue
                title = txt(tds[0])
                for href, label in re.findall(r'(?s)<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', row):
                    pdf = up.urljoin(u, href)
                    if pdf in seen:
                        continue
                    seen.add(pdf); found += 1
                    lab = txt(label)
                    add("SEBON", kind, title + (" (English)" if lab.lower().startswith("eng") else ""), pdf, u, "en" if lab.lower().startswith("eng") else "ne")
            if not found:
                break
            time.sleep(0.4)
    print("sebon: %d documents" % len([d for d in DOCS.values() if d["src"] == "SEBON"]))


# ---- NRB: category listings (title, date, link). Each link redirects straight to the PDF ----------------------------------------------------------------------------
# (category, kind, query, deepest page to ever read). Circulars and notices are very long lists, so they are read a few pages deeper on every run until the end or the cap.
NRB_CATS = [("acts", "Act", "", 20), ("acts-bylaws", "Act or bylaw", "?department=pdm", 20), ("directives", "Directive", "", 40), ("unified-directives", "Directive", "", 20), ("guidelines", "Guideline", "", 30),
            ("manual-guidelines", "Guideline", "", 20), ("policies", "Policy", "", 20), ("rules-by-laws", "Rule or bylaw", "", 20), ("monetary-policy", "Monetary policy", "", 30), ("enforcement-action", "Enforcement action", "", 30),
            ("circulars", "Circular", "", 90), ("pdm-circulars", "Circular", "?department=pdm", 30), ("notices", "Notice", "", 70), ("pdm-notices", "Notice", "?department=pdm", 30)]
NRB_DEPTS = ["bfr", "psd", "fxm", "nbfisd", "mfd", "bsd", "fisd", "lgd", "ofg", "bkd", "pdm", "red"]
MONTHS = {m: i + 1 for i, m in enumerate("January February March April May June July August September October November December".split())}
DEPTH = {}
STEP = int(os.environ.get("NP_NRB_STEP", "25"))


def listing_items(t, base):
    out = []
    for li in re.findall(r"(?s)<li>(.*?)</li>", t):
        m = re.search(r'<span class="text-primary">\s*<a href="([^"]+)"[^>]*>(.*?)</a>', li, re.S)
        if not m:
            continue
        d = re.search(r"([A-Z][a-z]+) (\d{1,2}), (20\d\d)", li)
        iso = "%s-%02d-%02d" % (d.group(3), MONTHS.get(d.group(1), 1), int(d.group(2))) if d else ""
        out.append((up.urljoin(base, m.group(1)), txt(m.group(2)), iso))
    return out


def resolve(item):
    """The listing link redirects to the file itself."""
    for i in range(2):
        try:
            r = requests.get(item, headers=H, timeout=(10, 30), verify=False, allow_redirects=False)
            loc = r.headers.get("location", "")
            if loc:
                return up.urljoin(item, loc)
            if r.status_code == 200 and "html" in r.headers.get("content-type", ""):
                m = re.search(r'href="([^"]+\.pdf)"', r.text)
                return up.urljoin(item, m.group(1)) if m else ""
        except Exception:
            pass
        time.sleep(1)
    return ""


def crawl_nrb(known):
    """known: item link -> pdf link, from earlier runs, so only new listing entries cost a request."""
    from concurrent.futures import ThreadPoolExecutor
    for cat, kind, q, cap in NRB_CATS:
        key = cat + q
        start = DEPTH.get(key, 0)
        pages = sorted(set([1, 2] + list(range(start + 1, min(cap, start + STEP) + 1))))
        last_ok = start
        for n in pages:
            print("nrb", key, n, len(DOCS), int(time.time() - T0), flush=True)
            u = "https://www.nrb.org.np/category/%s/%s%s" % (cat, "" if n == 1 else "page/%d/" % n, q)
            t = get(u)
            if not t:
                break
            items = listing_items(t, u)
            if not items:
                DEPTH[key] = 9999 if n > 1 else start
                break
            todo = [it for it in items if it[0] not in known]
            with ThreadPoolExecutor(8) as ex:
                got = list(ex.map(resolve, [it[0] for it in todo]))
            for (item, title, iso), pdf in zip(todo, got):
                if pdf:
                    known[item] = pdf
            for item, title, iso in items:
                pdf = known.get(item)
                if pdf:
                    add("NRB", kind, title, pdf, item)
                    dd = DOCS.get(pdf.split("#")[0])
                    if dd is not None:
                        dd["item"] = item
                        if iso:
                            dd["date"] = iso
            if n > start:
                last_ok = n
            time.sleep(0.2)
        if DEPTH.get(key) != 9999:
            DEPTH[key] = max(start, last_ok)
    for d in NRB_DEPTS:
        u = "https://www.nrb.org.np/departments/%s/" % d
        t = get(u)
        if t:
            for pdf, lab in pdf_links(t, u):
                add("NRB", "Directive" if re.search(r"directive|निर्देशन", lab, re.I) else "Policy or guideline", lab, pdf, u)
        time.sleep(0.3)
    print("nrb: %d documents" % len([d for d in DOCS.values() if d["src"] == "NRB"]))


def pdf_links(t, base):
    out = []
    for href, label in re.findall(r'(?s)<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', t):
        out.append((up.urljoin(base, href), txt(label)))
    return out


# ---- text ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
STOPW = set("the and for are that with this shall from have has not any such which will may been being their there these those into than then them they also under other more only when where what who whom its was were can could would should about after before between each over per all one two".split())


def usable(text):
    """False for scans and old Nepali fonts that come out as gibberish (Latin letters that are not English words)."""
    if len(text) < 300:
        return False
    dev = len(re.findall(r"[ऀ-ॿ]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    if dev > 0.25 * (dev + lat + 1):
        return dev > 300
    words = re.findall(r"[A-Za-z]{2,}", text.lower())
    if not words:
        return False
    return sum(w in STOPW for w in words) / len(words) > 0.06


def chunks(pages):
    out = []
    for pn, t in pages:
        t = re.sub(r"[ \t]+", " ", t)
        paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n|\n(?=\(?\d+[.)]|\([a-z०-९]+\))", t)]
        buf = ""
        for p in paras:
            if not p:
                continue
            if len(buf) + len(p) < 900:
                buf = (buf + " " + p).strip()
            else:
                if buf:
                    out.append([pn, buf])
                while len(p) > 1200:
                    cut = p.rfind(" ", 0, 1000); cut = cut if cut > 300 else 1000
                    out.append([pn, p[:cut]]); p = p[cut:].strip()
                buf = p
        if buf:
            out.append([pn, buf])
    return out[:1500]



LEGACY = ("preeti", "bishal", "himali", "kantipur", "sagarmatha", "pcs nepali")
PM = {"a": "ब", "b": "द", "c": "अ", "d": "म", "e": "भ", "f": "ा", "g": "न", "h": "ज", "i": "ष्", "j": "व", "k": "प", "l": "ि", "m": "फ", "n": "ल", "o": "य", "p": "उ", "q": "त्र", "r": "च", "s": "क", "t": "त", "u": "ग", "v": "ख", "w": "ध", "x": "ह", "y": "थ", "z": "श",
      "A": "ब्", "B": "द्", "C": "ऋ", "D": "म्", "E": "भ्", "F": "ँ", "G": "न्", "H": "ज्", "I": "क्ष्", "J": "व्", "K": "प्", "L": "ी", "M": "ः", "N": "ल्", "O": "इ", "P": "ए", "Q": "त्त", "R": "च्", "S": "क्", "T": "त्", "U": "ग्", "V": "ख्", "W": "ध्", "X": "ह्", "Y": "थ्", "Z": "श्",
      "!": "१", "@": "२", "#": "३", "$": "४", "%": "५", "^": "६", "&": "७", "*": "८", "(": "९", ")": "०", "-": "(", "_": ")", "[": "ृ", "]": "े", "{": "\x01", "}": "ै", "\\": "्", "|": "्र", "+": "ं", ";": "स", ":": "स्", "'": "ु", '"': "ू", ".": "।", "/": "र", "?": "रु", ">": "श्र", "<": "?", "`": "ञ", "~": "ञ्",
      "¥": "र्‍", "ª": "ङ", "Ë": "ङ्ग", "Î": "ङ्ख", "ˆ": "फ्", "÷": "/", "™": "द्द", "¡": "ज्ञ", "¢": "द्घ", "§": "ट्ट", "•": "ड्ड", "¿": "रु", "Ö": "ट्ठ", "æ": "“", "Æ": "”", "«": "्र", "0": "ण", "1": "ज्ञ", "2": "द्द", "3": "घ", "4": "द्ध", "5": "छ", "6": "ट", "7": "ठ", "8": "ड", "9": "ढ"}
PRE = [("Qm", "क्त"), ("em", "झ"), ("cf}", "औ"), ("cf]", "ओ"), ("cf", "आ"), ("O{", "ई"), ("pm", "ऊ"), ("P]", "ऐ"), ("If", "क्षा"), ("km", "फ")]


def preeti(t):
    for a, b in PRE:
        t = t.replace(a, b)
    t = "".join(PM.get(c, c) for c in t)
    cons = "[क-ह]"
    t = re.sub(r"्([ािीुूृेैोौ])", r"\1", t)
    t = re.sub(r"ि((?:" + cons + "्)*" + cons + ")", r"\1ि", t)
    t = re.sub(r"((?:" + cons + "्)*" + cons + "[ािीुूृेैोौंँ]*)\x01", r"र्\1", t)
    t = t.replace("\x01", "र्")
    t = t.replace("ाे", "ो").replace("ाै", "ौ").replace("ाा", "ा").replace("ोा", "ो").replace("ेा", "े")
    return t


def span_text(page):
    """Page text where text set in old Nepali fonts (Preeti and similar) is converted to Unicode."""
    out = []
    for b in page.get_text("dict").get("blocks", []):
        for ln in b.get("lines", []):
            parts = []
            for sp in ln.get("spans", []):
                tx = sp.get("text", "")
                parts.append(preeti(tx) if any(k in sp.get("font", "").lower() for k in LEGACY) else tx)
            out.append("".join(parts))
        out.append("")
    return "\n".join(out)


def read_pdf(data):
    import fitz
    doc = fitz.open(stream=data, filetype="pdf")
    return [(i + 1, span_text(pg)) for i, pg in enumerate(doc)][:400]


CONV = 2
OCR_T0 = None
OCR_BUDGET = int(os.environ.get("NP_OCR_SECS", "1800"))


def ocr_pdf(data, max_pages=60):
    """Reads scanned pages with Tesseract (Nepali and English), the same engine as the OCR tool on techtara.com.np."""
    import fitz, subprocess, tempfile
    doc = fitz.open(stream=data, filetype="pdf")
    pages, started = [], time.time()
    for i, pg in enumerate(doc):
        if i >= max_pages or time.time() - started > 420 or time.time() - OCR_T0 > OCR_BUDGET:
            break
        with tempfile.TemporaryDirectory() as td:
            fn = os.path.join(td, "p.png")
            pg.get_pixmap(dpi=170).save(fn)
            r = subprocess.run(["tesseract", fn, "stdout", "-l", "nep+eng", "--psm", "3"], capture_output=True, text=True, timeout=180)
            pages.append((i + 1, r.stdout))
    return pages



CUE_EN = re.compile(r"\b(shall|must|may not|prohibit\w*|not (?:be )?(?:allowed|permitted)|penalt\w*|fine[sd]?|limit\w*|not exceed\w*|at least|maximum|minimum|within \d+|no later than|per ?cent|percent|rupees|license|licence|cancel\w*|suspend\w*|comply|compliance|eligib\w*|required?)\b|%|Rs\.?", re.I)
CUE_NE = re.compile(r"पर्नेछ|हुनेछ|पर्ने|गर्नुपर्ने|गर्नु पर्नेछ|निषेध|जरिवाना|सजाय|बढीमा|कम्तीमा|भित्र|प्रतिशत|रु\.?|इजाजत|खारेज|निलम्बन|अनिवार्य|नपाउने|पाइने")
PURPOSE = re.compile(r"\b(purpose|objective|whereas|in order to|is hereby|hereby)\b|उद्देश्य|प्रयोजन|सम्बन्धमा|जारी गरिएको", re.I)


def keypoints(chs, n=6):
    """The sentences of a document that carry its rules: duties, limits, numbers, penalties and its purpose, in the document's own words (nothing is written by a model)."""
    sents = []
    for pn, t in chs:
        for x in re.split(r"(?<=[.?!।])\s+(?=[A-Z\u0900-\u097F(\"“0-9])", re.sub(r"\s+", " ", t)):
            x = x.strip()
            if 45 <= len(x) <= 320 and not re.match(r"^[\d\s.,()\-]+$", x) and len(re.findall(r"[A-Za-z\u0900-\u097F]", x)) > 30:
                sents.append((pn, x))
    if not sents:
        return []
    sc = []
    for i, (pn, x) in enumerate(sents):
        v = len(CUE_EN.findall(x)) + 1.2 * len(CUE_NE.findall(x)) + (0.8 if re.search(r"\d", x) else 0) + (1.5 if PURPOSE.search(x) and i < 12 else 0) + (1.0 if i < 4 else 0)
        sc.append((v, i))
    top = sorted(sorted(sc, reverse=True)[:n], key=lambda z: z[1])
    out, seen = [], set()
    for v, i in top:
        if v < 1.5 and len(out) >= 2:
            continue
        k = sents[i][1][:50]
        if k not in seen:
            seen.add(k); out.append([sents[i][0], sents[i][1]])
    return out


def residue(did):
    """Text converted with the first version of the old-font converter still carries a few tell-tale mistakes."""
    try:
        f = json.load(gzip.open("%s/t/%s.json.gz" % (OUT, did)))
        return bool(re.search("उत्तफ|षार्|सम्भफ|भफौ|वषार्", " ".join(c[1] for c in f["c"])))
    except Exception:
        return False


def write_gz(path, obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as g:
        g.write(raw)
    open(path, "wb").write(buf.getvalue())


def terms(text):
    return [w for w in re.findall(r"[a-z]{4,}|[ऀ-ॿ]{3,}", text.lower()) if w not in STOPW]


def main():
    old, known = {}, {}
    try:
        j = json.load(open(OUT + "/index.json"))
        old = {d["pdf"]: d for d in j["docs"]}
        known = {d["item"]: d["pdf"] for d in j["docs"] if d.get("item")}
        DEPTH.update(j.get("depth", {}))
    except Exception:
        pass
    crawl_sebon()
    try:
        crawl_nrb(known)
    except Exception as e:
        print("nrb crawl stopped early: %r" % e)
    for d in old.values():  # a document that dropped off a listing page is kept
        if d["pdf"] not in DOCS:
            DOCS[d["pdf"]] = {k: d[k] for k in ("src", "kind", "title", "pdf", "page", "date", "lang", "item") if k in d}
    PRI = {"Act": 0, "Regulation": 1, "Bylaw": 1, "Directive": 1, "Rule or bylaw": 1, "Act or bylaw": 0, "Compiled law": 1, "Guideline": 2, "Policy": 2, "Policy or guideline": 2, "Monetary policy": 3, "Circular": 4, "Enforcement action": 4, "Notice": 5, "Press release": 6}
    for pdf in sorted(DOCS, key=lambda p: (PRI.get(DOCS[p]["kind"], 5), "" if not DOCS[p].get("date") else "~" + "".join(chr(255 - ord(c)) for c in DOCS[p]["date"]))):
        DOCS[pdf] = DOCS.pop(pdf)
    global T0, OCR_T0, READING
    READING = True
    T0 = time.time()
    OCR_T0 = time.time()
    today = time.strftime("%Y-%m-%d", time.gmtime())
    BUDGET_READ = 2000
    new = 0
    docs = []
    for pdf, m in DOCS.items():
        o = old.get(pdf)
        cutd = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 45 * 86400))
        dd = m.get("date") or ""
        recent = (not dd) or (dd[:len(dd)] >= cutd[:len(dd)])
        first = (o or {}).get("first") or (today if old and not o and recent else "")
        redo = bool(o) and o.get("ok") and o.get("cv") != CONV and residue(o.get("id"))
        scan_todo = redo or bool(o) and not o.get("ok") and o.get("note") == "no text layer" and not o.get("ocr") and time.time() - OCR_T0 < OCR_BUDGET
        if o and not scan_todo and not redo and (o.get("ok") or o.get("tries", 0) >= 3 or o.get("note") == "no text layer"):
            docs.append({**m, **{k: o[k] for k in ("id", "ok", "chars", "kw", "tries", "pages", "note", "ocr", "item", "cv") if k in o}, "first": first})
            continue
        if new >= MAX_NEW or time.time() - T0 > READ_SECS:
            docs.append({**m, "id": hashlib.md5(pdf.encode()).hexdigest()[:10], "ok": False, "tries": (o or {}).get("tries", 0), "pending": True, "first": first, "note": (o or {}).get("note", ""), "ocr": (o or {}).get("ocr", 0)})
            continue
        new += 1
        did = hashlib.md5(pdf.encode()).hexdigest()[:10]
        data = get(pdf, binary=True)
        rec = {**m, "id": did, "ok": False, "tries": (o or {}).get("tries", 0) + (0 if scan_todo else 1), "first": first, "cv": CONV}
        if redo:
            rec["ocr"] = o.get("ocr", 0)
        if data and len(data) < 60e6:
            try:
                pages = read_pdf(data)
                full = "\\n".join(t for _, t in pages)
                if len(full) < 200 * max(1, min(len(pages), 3)) and (scan_todo or not o):
                    try:
                        pages = ocr_pdf(data); full = "\\n".join(t for _, t in pages); rec["ocr"] = 1
                    except Exception as e:
                        rec["note"] = "ocr failed: %r" % e
                if usable(full):
                    ch = chunks(pages)
                    write_gz("%s/t/%s.json.gz" % (OUT, did), {"t": m["title"], "src": m["src"], "u": pdf, "c": ch, "k": keypoints(ch)})
                    rec.update({"ok": True, "chars": len(full), "pages": len(pages), "kw": collections.Counter(terms(m["title"] + " " + full)).most_common(120)})
                else:
                    rec["note"] = "no text layer" if len(full) < 200 else "unreadable text"
            except Exception as e:
                rec["note"] = "unreadable: %r" % e
        docs.append(rec)
        time.sleep(0.3)
    # key points for documents read before this existed
    made = 0
    for d in docs:
        p = "%s/t/%s.json.gz" % (OUT, d.get("id"))
        if d.get("ok") and os.path.exists(p):
            try:
                f = json.load(gzip.open(p))
                if "k" not in f:
                    f["k"] = keypoints(f["c"]); write_gz(p, f); made += 1
            except Exception:
                pass
    print("key points added to %d older documents" % made)
    # keywords by tf-idf, so the website can find the right document for a question
    df = collections.Counter()
    for d in docs:
        kw = d.get("kw") or []
        for w in {(x[0] if isinstance(x, (list, tuple)) else x) for x in kw}:
            df[w] += 1
    N = max(1, sum(1 for d in docs if d.get("ok")))
    for d in docs:
        if d.get("kw") and isinstance(d["kw"][0], (list, tuple)):
            sc = sorted(((tf * math.log((N + 1) / (1 + df[w])), w) for w, tf in d["kw"]), reverse=True)[:70]
            d["kw"] = [w for _, w in sc]
    docs.sort(key=lambda d: (d["src"], d["kind"], d["date"] or "0"), reverse=False)
    json.dump({"updated": time.strftime("%Y-%m-%d", time.gmtime()), "count": len(docs), "ready": sum(1 for d in docs if d.get("ok")), "depth": DEPTH, "docs": docs}, open(OUT + "/index.json", "w"), ensure_ascii=False, separators=(",", ":"))
    slim = [{k: d[k] for k in ("id", "src", "kind", "title", "date", "pdf", "lang", "ok", "first", "pages") if k in d} for d in docs]
    json.dump({"updated": time.strftime("%Y-%m-%d", time.gmtime()), "count": len(docs), "ready": sum(1 for d in docs if d.get("ok")), "docs": slim}, open(OUT + "/lib.json", "w"), ensure_ascii=False, separators=(",", ":"))
    json.dump({d["id"]: d["kw"] for d in docs if d.get("ok") and d.get("kw") and isinstance(d["kw"][0], str)}, open(OUT + "/kw.json", "w"), ensure_ascii=False, separators=(",", ":"))
    print("rules: %d documents, %d readable, %d read this run, %d waiting" % (len(docs), sum(1 for d in docs if d.get("ok")), new, sum(1 for d in docs if d.get("pending"))))


if __name__ == "__main__":
    main()
