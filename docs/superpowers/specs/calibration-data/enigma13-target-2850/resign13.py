"""実戦の投了局面を評価（負けた側から見た目差・勝率・手数）と、2700 以上の人ごとの表（番号だけ）"""
import collections, json, statistics as st, sys
sys.path.insert(0,"experiments/selfplay/e13q")
from lib13 import *
G=[g for g in games()]; R=[g for g in G if g["res"]=="LOSE:RESIGN" and None not in g["moves"]]
e=KG(human=False); I=[(g,e.send(mvs(g["moves"]),400),e.send(mvs(g["moves"][:-6]),400)) for g in R]; X=[]
for g,i,j in I:
    m=len(g["moves"])%2; sg=1 if m==0 else -1; a,b=e.get(i)["rootInfo"],e.get(j)["rootInfo"]
    X.append(dict(R=g["R"][m],opp=g["R"][1-m],n=len(g["moves"]),d=-sg*a["scoreLead"],d6=-sg*b["scoreLead"],w=a["winrate"] if m==0 else 1-a["winrate"]))
e.close(); json.dump(X,open(D/"resign.json","w"))
q=lambda v:" ".join(f"{x:.1f}" for x in st.quantiles(v,n=10)[::2])+f"  median {st.median(v):.1f}"
for lab,c in(("all",lambda x:1),("loser>=2700",lambda x:x["R"]>=2700),("loser>=2600",lambda x:x["R"]>=2600)):
    Y=[x for x in X if c(x)]; print(lab,len(Y),"| deficit at resign (10/30/50/70/90%)",q([x["d"] for x in Y]),"| moves",q([x["n"] for x in Y]),"| loser wr>10%%: %d%%"%(100*sum(x["w"]>.1 for x in Y)/len(Y)),"deficit<5: %d%%"%(100*sum(x["d"]<5 for x in Y)/len(Y)))
GS={g["gid"]:g for g in G}; P=collections.defaultdict(list)
for l in open(D/"fit.jsonl"):
    r=json.loads(l); v={**r["ext"],**r["val"]}
    if r["R"]<2700 or r["act"] not in v or abs(r["lead"])>6: continue
    g=GS[r["id"][0]]; p=r["id"][1]; P[g["ids"][p%2]].append((max(0,r["val"].get(r["best"],r["lead"])-v[r["act"]]),r["act"]==r["best"],g["times"][p],r["R"]))
print("person n meanR loss top1 >=3 | time median p90 (close positions)")
for k,(u,v) in enumerate(sorted(P.items(),key=lambda t:-st.mean(x[3] for x in t[1]))):
    t=sorted(x[2] for x in v)
    if len(v)>=20: print(f"#{k:2d} {len(v):4d} {st.mean(x[3] for x in v):.0f} {st.mean(x[0] for x in v):.2f} {100*st.mean(x[1] for x in v):.0f}% {100*st.mean(x[0]>=3 for x in v):.1f}% | {t[len(t)//2]:.1f} {t[int(.9*len(t))]:.1f}")
