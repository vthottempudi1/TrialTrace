import json,glob,sys
from trialtrace.safety.safety_llm import reading_from_answer
def run(v,reader="reader_a"):
    cases={}
    for f in glob.glob(f"evals/safety_{v}/naturalistic/*/cases.json"):
        for c in json.load(open(f,encoding="utf-8")): cases[c["case_id"]]=c
    o=json.load(open(f"evals/safety_{v}/run/outputs_{reader}.json"))
    ch=[]
    for cid,r in o.items():
        old=r["reading"]; llm=old.get("llm") or {}
        text=llm.get("text")
        if not text: continue
        c=cases[cid]
        new=reading_from_answer(c["pmid"],c["abstract"],text,target_nct_id=c["nct_id"]).model_dump(mode="json")
        key=lambda s:(s["sentence"],s["kind"],s.get("term"),s.get("arm"),s.get("count"),s.get("percent"),s.get("population"))
        a={key(s) for s in old["statements"]}; b={key(s) for s in new["statements"]}
        if a!=b: ch.append((cid,sorted(a-b,key=str),sorted(b-a,key=str)))
    return ch
if __name__=="__main__":
    for v in sys.argv[1:]:
        ch=run(v); print(v,"cases changed:",len(ch))
        for x in ch: print(" ",x[0],"\n   lost:",x[1],"\n   gained:",x[2])
