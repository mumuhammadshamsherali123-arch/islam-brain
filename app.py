import json, os, re, sqlite3
from flask import Flask, jsonify, request, Response
import build_db

HERE = os.path.dirname(os.path.abspath(__file__))
DBP = build_db.DB
AGENT = os.environ.get("AGENT_URL", "https://adn-academy-api.onrender.com/api/agent")
app = Flask(__name__)

@app.after_request
def cors(r):
    r.headers["Access-Control-Allow-Origin"] = "*"
    r.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return r

def db():
    if not os.path.exists(DBP):
        build_db.main()
    c = sqlite3.connect("file:" + DBP + "?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c

STOP = set("""کیا کیسے کیوں کون کب کہاں ہے ہیں تھا تھے کی کے کا کو سے میں پر اور یا بھی نہیں نہ ایک یہ وہ جو اس ان تو ہو ہوتا ہوتی ہوتے کرنا کرتے کرتا کر کرو کریں
کے لیے لئے بارے بارہ کیا ہے की के का को से में पर और या भी नहीं एक यह वह जो इस उन तो है हैं था थे क्या कैसे क्यों कौन कब कहाँ कहां बारे लिए
في من على الى إلى عن ما هل هو هي ان أن لا the a an of in to is are what how why who""".split())

STOP |= set('کن کس کسے جاتی جاتا جاتے دی دیا دیتے گیا گئی گئے ہوئی ہوئے چاہیے سکتا سکتی کہ لیے بعد ساتھ والے والی والا تک'.split())
STOP = set(build_db.norm_ar(w) for w in STOP)

def tokens(q):
    out = []
    for t in re.split(r"[^\w\u0600-\u06FF\u0900-\u097F]+", q or ""):
        t = build_db.norm_ar(t).strip()
        if len(t) >= 2 and t not in STOP and not t.isdigit() and t not in out:
            out.append(t)
    return out[:12]

def fts_query(toks):
    return " OR ".join('"%s"' % t.replace('"', "") for t in toks)

def grade_info(gj):
    g = json.loads(gj or "[]")
    names = " ".join(x["grade"].lower() for x in g)
    if not g: lvl = "unknown"
    elif "sahih" in names and not any(k in names for k in ("daif", "da'if", "weak", "mawdu", "munkar")): lvl = "sahih"
    elif "hasan" in names and not any(k in names for k in ("daif", "da'if", "weak", "mawdu", "munkar")): lvl = "hasan"
    elif any(k in names for k in ("daif", "da'if", "weak", "mawdu", "munkar", "fabricated")): lvl = "weak"
    else: lvl = "mixed"
    return lvl, g

def ayah_dict(r):
    return {"type": "quran", "ref": "%s %d:%d" % (r["sura_en"], r["sura"], r["aya"]), "sura": r["sura"], "aya": r["aya"], "sura_ar": r["sura_ar"],
            "arabic": r["ar"], "urdu": r["ur"], "hindi": r["hi"], "translation_note": "اردو: فتح محمد جالندھری / हिंदी: सुहैल फ़ारूक़ ख़ान व सैफ़ुर्रहमान नदवी"}

def had_dict(r):
    lvl, g = grade_info(r["grades"])
    if lvl == "unknown" and r["book"] in ("bukhari", "muslim"):
        lvl = "sahih"; g = [{"scholar": "صحیحین (امت کا اجماع بر صحتِ کتاب)", "grade": "Sahih"}]
    return {"type": "hadith", "ref": "%s, حدیث %d" % (r["book_en"], r["num"]), "book": r["book"], "book_ar": r["book_ar"], "number": r["num"], "chapter_no": r["chapter"],
            "arabic": r["ar"], "urdu": r["ur"], "grade_level": lvl, "grades": g,
            "note": "یہ حدیث نمبر sunnah.com کے نمبرنگ کے مطابق ہے"}

def search_ayat(c, toks, n):
    if not toks: return []
    sql = "SELECT a.* FROM ayat_fts f JOIN ayat a ON a.id=f.rowid WHERE ayat_fts MATCH ? ORDER BY bm25(ayat_fts) LIMIT ?"
    seen, out = set(), []
    for q in ((" AND ".join('"%s"' % t for t in toks[:2]) if len(toks) > 1 else None), fts_query(toks)):
        if not q: continue
        for r in c.execute(sql, (q, n)).fetchall():
            if r["id"] not in seen and len(out) < n: seen.add(r["id"]); out.append(ayah_dict(r))
    return out

def search_had(c, toks, n, book=None):
    if not toks: return []
    sql = "SELECT a.*, bm25(had_fts) AS s FROM had_fts f JOIN ahadith a ON a.id=f.rowid WHERE had_fts MATCH ?"
    args = [fts_query(toks)]
    if book: sql += " AND a.book=?"; args.append(book)
    sql += " ORDER BY s LIMIT ?"; args.append(n * 4)
    rows = c.execute(sql, args).fetchall()
    out = []
    for r in rows:
        d = had_dict(r)
        pen = {"sahih": -3, "hasan": -1, "mixed": 0, "unknown": 1, "weak": 5}[d["grade_level"]]
        out.append((r["s"] + pen, d))
    out.sort(key=lambda x: x[0])
    return [d for _, d in out[:n]]

@app.route("/api/health")
def health():
    c = db()
    return jsonify(ok=True, ayat=c.execute("select count(*) from ayat").fetchone()[0], ahadith=c.execute("select count(*) from ahadith").fetchone()[0])

@app.route("/api/ayah")
def ayah():
    m = re.match(r"^(\d+):(\d+)(?:-(\d+))?$", request.args.get("ref", ""))
    if not m: return jsonify(error="ref=2:255 या 2:255-257"), 400
    s, a1 = int(m.group(1)), int(m.group(2)); a2 = int(m.group(3) or a1)
    rows = db().execute("SELECT * FROM ayat WHERE sura=? AND aya BETWEEN ? AND ? ORDER BY aya LIMIT 40", (s, a1, a2)).fetchall()
    return jsonify(results=[ayah_dict(r) for r in rows])

@app.route("/api/hadith")
def hadith():
    try: n = int(request.args.get("n", ""))
    except ValueError: return jsonify(error="book=bukhari&n=1"), 400
    r = db().execute("SELECT * FROM ahadith WHERE book=? AND num=?", (request.args.get("book", ""), n)).fetchone()
    return jsonify(result=had_dict(r) if r else None)

import numpy as np, time as _time
MD = os.path.join(HERE, "model")
_B = {}
import io, glob
def _npy(name):
    p = os.path.join(MD, name)
    if os.path.exists(p): return np.load(p)
    data = b"".join(open(f, "rb").read() for f in sorted(glob.glob(p + ".p*")))
    return np.load(io.BytesIO(data))
def brain():
    if not _B:
        _B["words"] = json.load(open(os.path.join(MD, "vocab.json")))
        _B["idx"] = {w: i for i, w in enumerate(_B["words"])}
        _B["W"] = _npy("W.npy").astype(np.float32)
        _B["Wn"] = _B["W"] / (np.linalg.norm(_B["W"], axis=1, keepdims=True) + 1e-9)
        _B["idf"] = _npy("idf.npy").astype(np.float32)
        _B["DA"] = _npy("DA.npy").astype(np.float32)
        _B["DH"] = _npy("DH.npy").astype(np.float32)
    return _B

IDF_MIN = 1.2   # words more common than this are treated as filler
def qtoks(q):
    B = brain(); out = []
    for w in tokens(q):
        i = B["idx"].get(w)
        if i is None or B["idf"][i] >= IDF_MIN: out.append(w)
    return out or tokens(q)

def qvec(ws):
    B = brain(); ii = [B["idx"][w] for w in ws if w in B["idx"]]
    if not ii: return None, []
    v = (B["W"][ii] * B["idf"][ii][:, None]).sum(0); n = np.linalg.norm(v)
    return (v / n if n else None), ii

def neighbours(ii, k=3):
    B = brain(); out = []
    for i in ii:
        sims = B["Wn"] @ B["Wn"][i]
        for j in np.argsort(-sims)[1:k + 1]:
            w = B["words"][j]
            if sims[j] > 0.6 and w not in out and w not in STOP: out.append(w)
    return out

def dense(M, v, n):
    s = M @ v
    top = np.argpartition(-s, min(n, len(s) - 1))[:n]
    top = top[np.argsort(-s[top])]
    return [int(i) + 1 for i in top]

def fuse(lists, wts=(1.0, 0.7), k=60):
    sc = {}
    for w, lst in zip(wts, lists):
        for r, key in enumerate(lst): sc[key] = sc.get(key, 0) + w / (k + r)
    return sc

def smart_search(q, nq=5, nh=5, book=None):
    c = db(); ws = qtoks(q); v, ii = qvec(ws)
    exp = neighbours(ii, 3) if ii else []
    fq = search_ayat(c, ws, 25); fh = search_had(c, ws, 25, book)
    qk = [(x["sura"], x["aya"]) for x in fq]; hk = [(x["book"], x["number"]) for x in fh]
    dq, dh = [], []
    if v is not None:
        B = brain()
        for i in dense(B["DA"], v, 25):
            r = c.execute("SELECT sura, aya FROM ayat WHERE id=?", (i,)).fetchone()
            if r: dq.append((r[0], r[1]))
        for i in dense(B["DH"], v, 40):
            r = c.execute("SELECT book, num FROM ahadith WHERE id=?", (i,)).fetchone()
            if r and (not book or r[0] == book): dh.append((r[0], r[1]))
    sq = fuse([qk, dq]); sh = fuse([hk, dh])
    byq = {(x["sura"], x["aya"]): x for x in fq}; byh = {(x["book"], x["number"]): x for x in fh}
    def load_q(k):
        if k in byq: return byq[k]
        r = c.execute("SELECT * FROM ayat WHERE sura=? AND aya=?", k).fetchone(); return ayah_dict(r) if r else None
    def load_h(k):
        if k in byh: return byh[k]
        r = c.execute("SELECT * FROM ahadith WHERE book=? AND num=?", k).fetchone(); return had_dict(r) if r else None
    outq = [x for x in (load_q(k) for k, _ in sorted(sq.items(), key=lambda t: -t[1])[:nq]) if x]
    cand = [x for x in (load_h(k) for k, _ in sorted(sh.items(), key=lambda t: -t[1])[:nh * 3]) if x]
    pen = {"sahih": 0, "hasan": 1, "mixed": 2, "unknown": 3, "weak": 6}
    cand.sort(key=lambda x: -(sh[(x["book"], x["number"])] - 0.0015 * pen[x["grade_level"]]))
    return ws, exp, outq, cand[:nh]

_HITS = {}
def limited():
    ip = (request.headers.get("X-Forwarded-For", request.remote_addr) or "?").split(",")[0].strip()
    now = _time.time(); h = [t for t in _HITS.get(ip, []) if now - t < 86400]
    if len(h) >= 400 or sum(1 for t in h if now - t < 60) >= 30: return True
    h.append(now); _HITS[ip] = h
    if len(_HITS) > 5000: _HITS.clear()
    return False

@app.route("/api/search")
def search():
    if limited(): return jsonify(error="rate limit"), 429
    ws, exp, qs, hs = smart_search(request.args.get("q", ""), 10, 10, request.args.get("book"))
    typ = request.args.get("type", "all")
    return jsonify(tokens=ws, related=exp, quran=qs if typ in ("all", "quran") else [], hadith=hs if typ in ("all", "hadith") else [])


def wiki_ok(c):
    return c.execute("SELECT 1 FROM sqlite_master WHERE name='wiki'").fetchone() is not None

def wiki_search(q, lang, n=4):
    c = db()
    if not wiki_ok(c): return []
    toks = [t for t in tokens(q) if len(t) >= 2][:8]
    if not toks: return []
    sql = ("SELECT w.*, bm25(wiki_fts, 8.0, 1.0) AS s FROM wiki_fts f JOIN wiki w ON w.id=f.rowid "
           "WHERE wiki_fts MATCH ? ORDER BY s LIMIT 40")
    seen, rows, tries = set(), [], []
    if len(toks) > 1: tries.append((" AND ".join('"%s"' % t for t in toks[:4]), "exact"))
    tries.append((" OR ".join('"%s"' % t for t in toks), "near"))
    for mq, kind in tries:
        try: rs = c.execute(sql, (mq,)).fetchall()
        except Exception: rs = []
        for r in rs:
            if r["id"] in seen: continue
            seen.add(r["id"]); rows.append((r, kind))
        if len(rows) >= n: break
    # direct title hits: any 1-3 word phrase of the question equal to an article title
    cands = []
    for L in (3, 2, 1):
        for i in range(0, len(toks) - L + 1): cands.append(" ".join(toks[i:i + L]))
    for ph in cands:
        for r in c.execute("SELECT w.*, -100.0 AS s FROM wiki w WHERE lower(t_n) = ? LIMIT 4", (ph.lower(),)).fetchall():
            if r["id"] not in seen: seen.add(r["id"]); rows.append((r, "title"))
    isq = "en" if re.search(r"[A-Za-z]{3,}", q) and not re.search(r"[\u0600-\u06FF\u0900-\u097F]", q) else ("ur" if lang == "ur" else "hi")
    qn = " ".join(toks)
    def tkey(t):
        r, kind = t; tn = (r["t_n"] or "").split(" ")[0:1]
        title_hit = build_db.norm_ar(r["t"]).lower() in build_db.norm_ar(q).lower() or build_db.norm_ar(r["en"] or "-").lower() in build_db.norm_ar(q).lower()
        return (kind != "title" and not title_hit, kind not in ("title", "exact"), r["l"] != isq, r["s"])
    rows.sort(key=tkey)
    out = []
    for r, kind in rows[:n]:
        txt = re.sub(r"\s+", " ", r["x"]).strip()
        out.append({"type": "ilm", "title": r["t"], "lang": r["l"], "en_title": r["en"], "match": kind, "note": ("قریبی نتیجہ — عین جواب نہ ہو سکتا ہے" if kind == "near" else ""), "text": txt[:1400],
                    "source": "https://%s.wikipedia.org/wiki/%s" % (r["l"], r["t"].replace(" ", "_")), "license": "Wikipedia, CC BY-SA 4.0"})
    return out

@app.route("/api/ilm")
def ilm():
    if limited(): return jsonify(error="rate limit"), 429
    q = request.args.get("q", "")
    return jsonify(results=wiki_search(q, "hi" if re.search(r"[\u0900-\u097F]", q) else "ur", 8))

@app.route("/api/ask", methods=["POST", "GET"])
def ask():
    if limited(): return jsonify(error="مفت حد: 30 فی منٹ، 400 فی دن — تھوڑی دیر بعد کوشش کریں"), 429
    body = request.get_json(silent=True) or {}
    q = (body.get("q") or request.args.get("q") or "").strip()[:400]
    lang = body.get("lang") or request.args.get("lang") or ("hi" if re.search(r"[\u0900-\u097F]", q) else "ur")
    if not q: return jsonify(error="q required"), 400
    mode = body.get("mode") or request.args.get("mode") or "all"
    ilm_res = wiki_search(q, lang, 4) if mode in ("all", "ilm") else []
    if mode == "ilm":
        return jsonify(question=q, lang=lang, answer=("%d لیکھ ملے۔ متن ویکیپیڈیا سے لفظ بہ لفظ ہے۔" % len(ilm_res)) if ilm_res else "اس سوال کا واضح جواب ان لیکھوں میں نہیں ملا۔", ilm=ilm_res, disclaimer="یہ مشین کی تلاش ہے۔ صحت، قانون اور مالی معاملات میں ماہر سے رجوع کریں۔")
    ws, exp, qs, hs = smart_search(q, 5, 5)
    srcs = []
    for i, s in enumerate(qs, 1): s["tag"] = "Q%d" % i; srcs.append(s)
    for i, s in enumerate(hs, 1): s["tag"] = "H%d" % i; srcs.append(s)
    note = "احادیث کا ہندی ترجمہ ان ذرائع میں موجود نہیں، اس لیے عربی و اردو دی گئی ہے۔" if lang == "hi" else ""
    ans = ("%d آیات اور %d احادیث ملیں۔ متن اور حوالہ ڈیٹابیس سے لفظ بہ لفظ ہے؛ کوئی جملہ مشین نے گھڑا نہیں۔" % (len(qs), len(hs))) if srcs else "اس سوال پر منابع نہیں ملے۔"
    return jsonify(question=q, lang=lang, answer=ans, warning="نتائج مشین کی تلاش ہیں، ممکن ہے سب برابر متعلقہ نہ ہوں۔", note=note,
                   sources=srcs, ilm=ilm_res, keywords=ws, related_words=exp,
                   disclaimer="یہ مشین کی تلاش ہے، فتویٰ نہیں۔ فیصلے کے لیے کسی مستند عالم سے رجوع کریں۔")

PAGE = """<!doctype html><html lang=ur dir=rtl><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>اسلامی دماغ</title>
<style>body{font-family:system-ui,'Noto Naskh Arabic',serif;background:#0f1d26;color:#eee;margin:0;padding:12px;line-height:1.9}input,button,select{font-size:16px;padding:10px;border-radius:10px;border:0}input{width:100%;box-sizing:border-box;margin-bottom:8px}
button{background:#c9a24b;font-weight:700}.c{background:#17303f;border-radius:12px;padding:10px;margin:8px 0}.ar{font-size:22px;color:#ffe9b0}small{color:#9fb2c0}.g{display:inline-block;border-radius:8px;padding:0 8px;background:#2e9b5f}.w{background:#b4443a}</style>
<h2>📖 اسلامی دماغ</h2><input id=q placeholder="سوال لکھیں، مثلاً: نماز کی فضیلت"><select id=l><option value=ur>اردو</option><option value=hi>हिंदी</option></select> <button onclick=go()>پوچھو</button><div id=o></div>
<script>async function go(){const o=document.getElementById('o');o.innerHTML='<div class=c>تلاش ہو رہی ہے… (پہلی بار 1 منٹ لگ سکتا ہے)</div>';
try{const r=await fetch('/api/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({q:q.value,lang:l.value})});const j=await r.json();const E=s=>String(s).replace(/</g,'&lt;');
let h='<div class=c>'+E(j.answer||j.warning||'اس سوال پر منابع نہیں ملے۔').replace(/\\n/g,'<br>')+'</div>';
(j.sources||[]).forEach(s=>{h+='<div class=c><b>['+s.tag+'] '+E(s.ref)+'</b>'+(s.grade_level?' <span class="g '+(s.grade_level=='weak'?'w':'')+'">'+s.grade_level+'</span>':'')+'<div class=ar>'+E(s.arabic.slice(0,600))+'</div>'+E((l.value=='hi'&&s.hindi)?s.hindi:s.urdu.slice(0,600))+(s.grades?'<br><small>'+s.grades.map(g=>E(g.scholar+': '+g.grade)).join(' | ')+'</small>':'')+'</div>'});
o.innerHTML=h+'<small>'+E(j.disclaimer||'')+'</small>'}catch(e){o.innerHTML='<div class=c>خرابی: '+e+'</div>'}}</script></html>"""

@app.route("/")
def home():
    return Response(PAGE, mimetype="text/html")
