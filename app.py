import json, os, re, sqlite3, urllib.request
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

@app.route("/api/search")
def search():
    q = request.args.get("q", ""); typ = request.args.get("type", "all"); toks = tokens(q); c = db()
    res = {"tokens": toks}
    if typ in ("all", "quran"): res["quran"] = search_ayat(c, toks, 10)
    if typ in ("all", "hadith"): res["hadith"] = search_had(c, toks, 10, request.args.get("book"))
    return jsonify(res)

def call_agent(msg, timeout=80):
    req = urllib.request.Request(AGENT, data=json.dumps({"message": msg, "history": []}).encode(), headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (islam-brain)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode()).get("reply", "")

LANGNAME = {"ur": "اردو (Urdu script)", "hi": "हिंदी (Devanagari)"}

@app.route("/api/ask", methods=["POST"])
def ask():
    body = request.get_json(silent=True) or {}
    q = (body.get("q") or "").strip()[:500]
    lang = body.get("lang") if body.get("lang") in ("ur", "hi") else ("hi" if re.search(r"[\u0900-\u097F]", q) else "ur")
    if not q: return jsonify(error="q required"), 400
    orig = tokens(q); toks = []
    try:
        kw = call_agent("سوال سے تلاش کے 4 سے 8 اہم الفاظ اردو میں اور ان کے عربی مترادفات دو۔ صرف الفاظ، کاما سے الگ، کوئی اور بات نہیں۔ سوال: " + q, 40)
        for t in re.split(r"[,،\n]+", kw):
            for w in re.sub(r"[^\w\u0600-\u06FF]+", " ", build_db.norm_ar(t)).split():
                if len(w) >= 2 and w not in STOP and w not in toks: toks.append(w)
    except Exception:
        pass
    for w in orig:
        if w not in toks: toks.append(w)
    toks = toks[:16]
    c = db()
    qs, hs = [], []
    try:
        rr = call_agent("اس موضوع پر قرآن کی مشہور آیات کے حوالے صرف نمبر کی شکل میں لکھو (سورہ:آیت، جیسے 9:60)، کاما سے الگ، زیادہ سے زیادہ 4، کوئی اور لفظ نہیں۔ موضوع: " + q, 40)
        for m in re.finditer(r"(\d{1,3})\s*[:：]\s*(\d{1,3})", rr):
            row = c.execute("SELECT * FROM ayat WHERE sura=? AND aya=?", (int(m.group(1)), int(m.group(2)))).fetchone()
            if row and len(qs) < 3:
                d = ayah_dict(row); d["found_by"] = "ai_suggested_verified_in_db"
                if all(x["ref"] != d["ref"] for x in qs): qs.append(d)
    except Exception:
        pass
    for d in search_ayat(c, toks, 4):
        if len(qs) < 5 and all(x["ref"] != d["ref"] for x in qs): qs.append(d)
    hs = search_had(c, toks, 4)
    srcs = []
    for i, s in enumerate(qs, 1): s["tag"] = "Q%d" % i; srcs.append(s)
    for i, s in enumerate(hs, 1): s["tag"] = "H%d" % i; srcs.append(s)
    answer = ""
    if srcs and body.get("summary"):
        blocks = []
        for s in srcs:
            gl = "" if s["type"] == "quran" else " (%s)" % s["grade_level"]
            blocks.append("[%s] %s%s: %s" % (s["tag"], s["ref"], gl, re.sub(r"\s+", " ", s["urdu"])[:230]))
        prompt = ("صرف نیچے دیے منابع سے جواب دو، اپنی طرف سے آیت/حدیث/نمبر مت گھڑو۔ ہر بات کے ساتھ [Q1] یا [H2] جیسا ٹیگ لکھو۔ صرف متعلقہ منابع لو۔ "
                  "اگر واضح جواب نہ ملے تو کہو کہ اس میں واضح جواب نہیں، کسی عالم سے پوچھیں۔ فتویٰ نہ دو، تعارف یا سلام نہ لکھو، متن نقل نہ کرو، زیادہ سے زیادہ 6 جملے۔ زبان: %s۔\n"
                  "سوال: %s\nمنابع:\n%s" % (LANGNAME[lang], q, "\n".join(blocks)))
        prompt = prompt[:2900]
        try:
            answer = call_agent(prompt).strip()
            ok = {s["tag"] for s in srcs}
            answer = re.sub(r"\(((?:Q|H)\d+)\)", r"[\1]", answer)
            for t in set(re.findall(r"\[((?:Q|H)\d+)\]", answer)):
                if t not in ok: answer = answer.replace("[%s]" % t, "")
            cited = set(re.findall(r"\[((?:Q|H)\d+)\]", answer))
            if cited: srcs = [s for s in srcs if s["tag"] in cited]
        except Exception:
            answer = ""
    warn = "نتائج مشین کی تلاش ہیں، ممکن ہے سب برابر متعلقہ نہ ہوں؛ متن اور حوالہ ڈیٹابیس سے لفظ بہ لفظ ہے۔"
    return jsonify(question=q, lang=lang, answer=answer, warning=warn, sources=srcs, keywords=toks,
                   disclaimer="یہ مشین کی تلاش ہے، فتویٰ نہیں۔ اصل متن اور حوالہ نیچے ڈیٹابیس سے لفظ بہ لفظ ہے؛ فیصلے کے لیے کسی مستند عالم سے رجوع کریں۔")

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
