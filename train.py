
import sqlite3,json,re,time,numpy as np
from gensim.models import Word2Vec
import build_db
TOK=re.compile(r"[\w\u0600-\u06FF\u0900-\u097F]+")
def toks(s): return [w for w in TOK.findall(build_db.norm_ar(s or "")) if len(w)>=2][:400]
class Corp:
    def __iter__(self):
        c=sqlite3.connect("brain.db")
        for r in c.execute("select ar,ur,hi from ayat"):
            t=toks(" ".join(x or "" for x in r))
            for _ in range(3): yield t
        for r in c.execute("select ar,ur from ahadith"):
            yield toks(" ".join(x or "" for x in r))
t=time.time()
m=Word2Vec(vector_size=96,window=8,min_count=4,sg=1,negative=6,workers=1,epochs=5,seed=7,max_vocab_size=300000)
m.build_vocab(Corp()); m.train(Corp(),total_examples=m.corpus_count,epochs=m.epochs)
words=list(m.wv.index_to_key); idx={w:i for i,w in enumerate(words)}
W=m.wv.vectors.astype(np.float32)
df=np.zeros(len(words),np.float32); N=0
c=sqlite3.connect("brain.db")
def docs():
    for r in c.execute("select ar,ur,hi from ayat order by id"): yield toks(" ".join(x or "" for x in r))
    for r in c.execute("select ar,ur from ahadith order by id"): yield toks(" ".join(x or "" for x in r))
for d in docs():
    N+=1
    for w in set(d):
        if w in idx: df[idx[w]]+=1
idf=np.log((N+1)/(df+1)).astype(np.float32)+0.0
def vec(d):
    ii=[idx[w] for w in d if w in idx]
    if not ii: return np.zeros(96,np.float32)
    v=(W[ii]*idf[ii][:,None]).sum(0); return v/(np.linalg.norm(v)+1e-9)
V=[vec(d) for d in docs()]
na=c.execute("select count(*) from ayat").fetchone()[0]
import os; os.makedirs("model",exist_ok=True)
json.dump(words,open("model/vocab.json","w"),ensure_ascii=False)
np.save("model/W.npy",W.astype(np.float16)); np.save("model/idf.npy",idf.astype(np.float16))
np.save("model/DA.npy",np.array(V[:na],np.float16)); np.save("model/DH.npy",np.array(V[na:],np.float16))
print("trained",round(time.time()-t),len(words),na,len(V)-na)
