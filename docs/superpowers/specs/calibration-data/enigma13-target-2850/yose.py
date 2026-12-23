"""ヨセ: (1) 強い人の損と検証役の期待損失 (2) 自己対局で AI がヨセ入り後に打った手の損（リード別）"""
import collections, glob, json, os, re, sys
sys.path.insert(0, "experiments/selfplay/e13q")
from lib13 import *
X=[]
for l in open(D/"fit.jsonl"):
    r=json.loads(l); v={**r["ext"],**r["val"]}
    if r["act"] not in v: continue
    b=r["val"].get(r["best"],r["lead"])
    def m(ml):
        src=v if ml is None else r["val"]; pol={k:q for k,q in r["H"]["proyear_2023"] if k in src and (ml is None or b-src[k]<=ml)} or {r["best"]:1}; z=sum(pol.values())
        return [sum(q*max(0,b-v.get(k,b)) for k,q in pol.items())/z, sum(q for k,q in pol.items() if b-v.get(k,b)>=1)/z, sum(q for k,q in pol.items() if b-v.get(k,b)>=2)/z]
    h=max(0,b-v[r["act"]]); X.append((r["R"],r["id"][1],abs(r["lead"]),[h,h>=1,h>=2],[.45*a+.55*c for a,c in zip(m(None),m(3.0))]))
f=lambda Y,i:"%.2f/%.0f%%/%.0f%%"%(sum(y[i][0] for y in Y)/len(Y),100*sum(y[i][1] for y in Y)/len(Y),100*sum(y[i][2] for y in Y)/len(Y))
print("(1) loss per move / >=1pt / >=2pt")
for lo,hi in((75,100),(100,300)):
    for a,c in((0,3),(3,8),(8,99)):
        for R0,R1 in((2500,2700),(2700,3000)):
            Y=[x for x in X if lo<=x[1]<hi and a<=x[2]<c and R0<=x[0]<R1]
            if len(Y)>=20: print(f"moves {lo}-{hi} |lead| {a}-{c} R{R0}-{R1} n={len(Y)} human {f(Y,3)} opponent-bot {f(Y,4)}")
print("(2) AI moves after the endgame check says yose: n/game, loss/move, >=1pt per game, >=2pt per game")
for d in sys.argv[1:]:
    M=collections.defaultdict(dict); G=set(); T=collections.defaultdict(list); opp=collections.defaultdict(list)
    for l in open(d+"/moves.jsonl",encoding="utf8"):
        r=json.loads(l); M[(r["arm"],r["seed"])][r["depth"]]=r
    for g in glob.glob(d+"/logs/*.log"):
        a,s,_=os.path.basename(g).rsplit("_",2); k=(a,int(s)); G.add(k)
        ds=[int(x) for l in open(g,encoding="utf8",errors="replace") for x in re.findall(r"Endgame check: depth=(\d+) .*-> yose",l)]
        if not ds: continue
        for p,r in M[k].items():
            if p<=min(ds) or r["trailing_pass"]: continue
            ld=(r["lead_before_ai"] or 0); b="behind >6" if ld<-6 else "behind 2-6" if ld<-2 else "even +-2" if ld<2 else "ahead 2+"
            (T if r["is_ai"] else opp)[b].append(r["loss"] or 0)
    n=max(1,len(G)); print(d.split("q28-")[-1], "arm", sorted({k[0] for k in G}), "games", n)
    for b in("behind >6","behind 2-6","even +-2","ahead 2+"):
        for who,Q in(("AI",T[b]),("opp",opp[b])):
            if Q: print(f"   {b:10s} {who:3s} {len(Q)/n:5.1f}/game loss {sum(Q)/len(Q):.2f}  >=1: {sum(q>=1 for q in Q)/n:.2f}  >=2: {sum(q>=2 for q in Q)/n:.2f}")
