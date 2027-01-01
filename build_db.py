import json, re, sqlite3, sys, time, urllib.request, os
HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "brain.db")
HB = "https://cdn.jsdelivr.net/gh/fawazahmed0/hadith-api@1/editions/"
HB2 = "https://raw.githubusercontent.com/fawazahmed0/hadith-api/1/editions/"
QB = "https://api.alquran.cloud/v1/quran/"
BOOKS = [("bukhari", "Sahih al-Bukhari", "صحيح البخاري"), ("muslim", "Sahih Muslim", "صحيح مسلم"),
         ("abudawud", "Sunan Abi Dawud", "سنن أبي داود"), ("tirmidhi", "Jami at-Tirmidhi", "جامع الترمذي"),
         ("nasai", "Sunan an-Nasa'i", "سنن النسائي"), ("ibnmajah", "Sunan Ibn Majah", "سنن ابن ماجه")]
TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")

def norm_ar(s):
    s = TASHKEEL.sub("", s or "").replace("\u093c", "")
    s = re.sub("[\u0622\u0623\u0625\u0671]", "\u0627", s)
    s = re.sub("[\u0649\u06cc\u06d2\u06d3\u06d0]", "\u064a", s)
    s = s.replace("\u06a9", "\u0643")
    s = re.sub("[\u0629\u06c1\u06c3\u06be\u06d5]", "\u0647", s)
    s = re.sub("[\u0624\u06c7]", "\u0648", s)
    return s

def fetch(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "islam-brain"}), timeout=120) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            print("retry", url, e, file=sys.stderr); time.sleep(2 + i * 2)
    raise RuntimeError("fetch failed " + url)

def fetch_any(name):
    try: return fetch(HB + name + ".json", 2)
    except Exception: return fetch(HB2 + name + ".json", 3)

def build_wiki(c):
    import glob, gzip
    parts = sorted(glob.glob(os.path.join(HERE, "data", "wiki.jsonl.gz.p*")))
    if not parts: print("no wiki data"); return
    raw = gzip.decompress(b"".join(open(p, "rb").read() for p in parts)).decode("utf-8")
    c.execute("CREATE TABLE wiki(id INTEGER PRIMARY KEY, l TEXT, t TEXT, en TEXT, x TEXT, t_n TEXT, x_n TEXT)")
    n = 0
    for line in raw.splitlines():
        try: d = json.loads(line)
        except Exception: continue
        n += 1
        t = d["t"]; en = d.get("en") or (t if d["l"] == "en" else "")
        c.execute("INSERT INTO wiki VALUES(?,?,?,?,?,?,?)", (n, d["l"], t, en, d["x"], norm_ar(t + " " + (en if en != t else "")), norm_ar(d["x"])))
    c.executescript("""
    CREATE VIRTUAL TABLE wiki_fts USING fts5(t_n, x_n, content='wiki', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
    INSERT INTO wiki_fts(rowid, t_n, x_n) SELECT id, t_n, x_n FROM wiki;
    CREATE INDEX ix_w ON wiki(l);
    """)
    print("wiki", n)

def main():
    if os.path.exists(DB): os.remove(DB)
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE ayat(id INTEGER PRIMARY KEY, sura INT, aya INT, sura_ar TEXT, sura_en TEXT, ar TEXT, ar_n TEXT, ur TEXT, hi TEXT, ur_n TEXT, hi_n TEXT);
    CREATE TABLE ahadith(id INTEGER PRIMARY KEY, book TEXT, book_en TEXT, book_ar TEXT, num INT, ar TEXT, ar_n TEXT, ur TEXT, grades TEXT, chapter INT, ur_n TEXT);
    """)
    ed = {k: fetch(QB + k)["data"]["surahs"] for k in ("quran-uthmani", "ur.jalandhry", "hi.hindi")}
    n = 0
    for si, s in enumerate(ed["quran-uthmani"]):
        for ai, a in enumerate(s["ayahs"]):
            ur = ed["ur.jalandhry"][si]["ayahs"][ai]["text"]; hi = ed["hi.hindi"][si]["ayahs"][ai]["text"]
            n += 1
            c.execute("INSERT INTO ayat VALUES(?,?,?,?,?,?,?,?,?,?,?)", (n, s["number"], a["numberInSurah"], s["name"], s["englishName"], a["text"], norm_ar(a["text"]), ur, hi, norm_ar(ur), norm_ar(hi)))
    print("ayat", n)
    for key, en, ar_name in BOOKS:
        A = fetch_any("ara-" + key)["hadiths"]; U = {h["hadithnumber"]: h for h in fetch_any("urd-" + key)["hadiths"]}
        k = 0
        for h in A:
            u = U.get(h["hadithnumber"], {})
            g = [{"scholar": x["name"], "grade": x["grade"]} for x in (h.get("grades") or [])]
            c.execute("INSERT INTO ahadith(book,book_en,book_ar,num,ar,ar_n,ur,grades,chapter,ur_n) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (key, en, ar_name, h["hadithnumber"], h["text"], norm_ar(h["text"]), u.get("text", ""), json.dumps(g, ensure_ascii=False), (h.get("reference") or {}).get("book"), norm_ar(u.get("text", ""))))
            k += 1
        print(key, k, "urdu:", len(U))
    c.executescript("""
    CREATE VIRTUAL TABLE ayat_fts USING fts5(ar_n, ur_n, hi_n, content='ayat', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
    INSERT INTO ayat_fts(rowid, ar_n, ur_n, hi_n) SELECT id, ar_n, ur_n, hi_n FROM ayat;
    CREATE VIRTUAL TABLE had_fts USING fts5(ar_n, ur_n, content='ahadith', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
    INSERT INTO had_fts(rowid, ar_n, ur_n) SELECT id, ar_n, ur_n FROM ahadith;
    CREATE INDEX ix_a ON ayat(sura, aya); CREATE INDEX ix_h ON ahadith(book, num);
    """)
    build_wiki(c)
    c.commit(); c.execute("VACUUM"); c.close()
    print("done", os.path.getsize(DB) // 1024 // 1024, "MB")

if __name__ == "__main__":
    main()
