# Islam Brain

Quran (6236 ayat: Arabic, Urdu Jalandhry, Hindi) + Kutub Sittah (34,532 ahadith: Arabic + Urdu, with scholar grades).
Data: alquran.cloud and fawazahmed0/hadith-api, built into SQLite FTS at deploy time.
AI never supplies verse/hadith text: answers cite only retrieved sources; sources are returned verbatim from the database.

Endpoints: /api/health, /api/ayah?ref=2:255, /api/hadith?book=bukhari&n=1, /api/search?q=..., POST /api/ask {q, lang: ur|hi}

Not a fatwa. Ask a qualified scholar.
