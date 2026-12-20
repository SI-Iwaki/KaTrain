"""30・40・50 手目のリードの帯ごとに、その局を最後に勝った数を数える（同じ局を最大 3 回数える。KataGo 不要・標準出力は ASCII のみ）。

使い方: python deficit_lead_at.py experiments/selfplay/<dir> [<dir> ...]
"""
import json,sys,collections,glob
res={}; pts=collections.defaultdict(list)
for d in sys.argv[1:]:
    ms=collections.defaultdict(list)
    for l in open(d+"/moves.jsonl",encoding="utf-8"):
        m=json.loads(l); ms[(m["arm"],m["seed"])].append(m)
    for l in open(d+"/games.jsonl",encoding="utf-8"):
        g=json.loads(l); k=(g["arm"],g["seed"]); w=(g.get("result") or g.get("outcome"))
        a=[m for m in ms[k] if m["is_ai"]]
        for t in (30,40,50):
            x=min(a,key=lambda m:abs(m["depth"]-t)); pts[t].append((x["lead_before_ai"],w,"9d" in str(g)))
for t in pts:
    print("lead at move",t)
    for lo,hi in ((-99,-20),(-20,-15),(-15,-12),(-12,-8),(-8,-5),(-5,-2),(-2,99)):
        r=[w for l,w,_ in pts[t] if lo<=l<hi]
        print("  [%d,%d) n=%d win=%d"%(lo,hi,len(r),sum(str(w).startswith("win") for w in r)))
