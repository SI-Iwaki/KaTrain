"""report_lowering_stock.py の結果（JSON）の集計。KataGo 不要。

    python report_lowering_agg.py 19 report-lowering-19-smoke-20261221.json report-lowering-19a-20261221.json report-lowering-19b-20261221.json
    python report_lowering_agg.py 13 report-lowering-13-20261221.json

腕は off / off2（off の走らせ直し＝探索の揺れ）/ lite（guard だけ 0.9 にして target と surplus は OFF。それでも約 8 つの変更の束は全部 ON になる）/ on（ユーザー設定）。
局ごとの差（on − off など）の平均と、局を単位にしたブートストラップの 95% 区間を出す。
"""
import json,collections,random,statistics as st,sys
size=int(sys.argv[1]);W={13:50,19:110}[size]
L=[json.load(open(f,encoding="utf-8")) for f in sys.argv[2:]]
R=[r for d in L for r in d["rows"]];rep0={}
for d in L: rep0.update(d["reports"])
A=("off","off2","lite","on")
best=lambda r,a:r["arms"][a]["move"]==r["best"]
met=lambda r,a:r["met"].get(r["arms"][a]["move"]) or {}
print("== as played")
for g,x in sorted(rep0.items()):
    c=x["color"];o="W" if c=="B" else "B";s=x["stats"];print("  ",g[5:],c,x["moves"],"lead %+.0f"%x["final_lead"],"own top1 %.1f top5 %.1f acc %.1f | opp top1 %.1f top5 %.1f acc %.1f"%tuple(v*k for p in(c,o) for v,k in((s[p]["ai_top_move"],100),(s[p]["ai_top5_move"],100),(s[p]["accuracy"],1))))
def acc(sel,a):
    n=D=0
    for r in sel:
        l=max(0,met(r,a).get("loss") or 0);w=max(.05,min(1,max(r["cx"],l/4)));n+=l*w;D+=w
    return 100*.75**(n/(D or 1e-6))
def boot(z):
    random.seed(1);b=sorted(st.mean(random.choices(z,k=len(z))) for _ in range(10000));return round(b[250],1),round(b[9750],1)
def rep(name,sel,ci=True):
    g=collections.defaultdict(list)
    for r in sel:g[r["game"]].append(r)
    if not sel:return
    print("==",name,len(g),"games",len(sel),"turns")
    for a in A:
        z=[met(r,a) for r in sel if not best(r,a) and met(r,a)]
        print("  %-5s top1 %.1f%% acc %.1f | E/turn %.2f loss/turn %.2f | off-best %d E %.2f find %.2f hp %.2f E>=2 %d find>=.5 %d hp<5%% %d"%(a,100*sum(best(r,a) for r in sel)/len(sel),acc(sel,a),st.mean(met(r,a).get("e",0) for r in sel),st.mean(max(0,met(r,a).get("loss") or 0) for r in sel),len(z),st.mean(m["e"] for m in z),st.mean(m["find"] for m in z),st.mean(m["hp"] for m in z),sum(m["e"]>=2 for m in z),sum(m["find"]>=.5 for m in z),sum(m["hp"]<.05 for m in z)))
    if ci:
        for a in A[1:]:
            x=[(sum(best(r,a) for r in v)-sum(best(r,"off") for r in v))/len(v)*100 for v in g.values()];y=[acc(v,a)-acc(v,"off") for v in g.values()]
            e=[st.mean(met(r,a).get("e",0)-met(r,"off").get("e",0) for r in v) for v in g.values()]
            print("  %-5s-off top1 %+.1fpt %s  acc %+.1f %s E/turn %+.2f"%(a,st.mean(x),boot(x),st.mean(y),boot(y),st.mean(e)),[round(v,1) for v in x])
        x=[(sum(best(r,"on") for r in v)-sum(best(r,"lite") for r in v))/len(v)*100 for v in g.values()];print("  on-lite top1 %+.1fpt %s"%(st.mean(x),boot(x)))
rep("all",R);rep(f"depth<{W}",[r for r in R if r["depth"]<W]);rep(f"depth>={W}",[r for r in R if r["depth"]>=W]);rep("yose",[r for r in R if r["yose"]])
for lo,hi in((-999,0),(0,6),(6,10),(10,20),(20,50),(50,999)): rep(f"lead {lo}..{hi}",[r for r in R if lo<=r["lead"]<hi],False)
print("played move == best (as played) %.1f%% vs off arm %.1f%%"%(100*sum(r["actual"]==r["best"] for r in R)/len(R),100*sum(best(r,"off") for r in R)/len(R)))
print("live acc<=50 share %.2f"%(sum((r["live_acc"] or 100)<=50 for r in R)/len(R)))
print("kinds",{a:dict(collections.Counter(r["arms"][a]["kind"] for r in R)) for a in A})
print("best->other",collections.Counter(r["arms"]["on"]["kind"] for r in R if best(r,"off") and not best(r,"on")),"reverse",collections.Counter(r["arms"]["on"]["kind"] for r in R if not best(r,"off") and best(r,"on")))
for lab,sel in(("best->other",[r for r in R if best(r,"off") and not best(r,"on")]),("other->other'",[r for r in R if not best(r,"off") and not best(r,"on") and r["arms"]["off"]["move"]!=r["arms"]["on"]["move"]])):
    ps=[(met(r,"off"),met(r,"on")) for r in sel if met(r,"off") and met(r,"on")]
    print(" ",lab,len(ps)," | ".join("%s %.2f->%.2f"%(k,st.mean(max(0,p[0][k]) for p in ps),st.mean(max(0,p[1][k]) for p in ps)) for k in("loss","e","find","hp")))
z=[r for r in R if r["arms"]["on"]["kind"]=="fallback" and met(r,"on") and r["best"] in r["met"]]
if z:
    B=[r["met"][r["best"]] for r in z];P=[met(r,"on") for r in z]
    print("fallback n",len(z),"lead med",st.median(r["lead"] for r in z),"loss %.2f max %.1f E %.2f->%.2f find %.2f->%.2f ratio<.7 %d, of which best E>=1: %d"%(st.mean(p["loss"] for p in P),max(p["loss"] for p in P),st.mean(b["e"] for b in B),st.mean(p["e"] for p in P),st.mean(b["find"] for b in B),st.mean(p["find"] for p in P),sum(p["e"]<.7*b["e"] for p,b in zip(P,B)),sum(p["e"]<.7*b["e"] and b["e"]>=1 for p,b in zip(P,B))))
big=[r for r in z if met(r,"on")["loss"]>2.5]
print("fallback loss>2.5 n",len(big),"min verified lead after",min((met(r,"on")["lead"] for r in big),default=None),[(r["game"][5:],r["depth"],round(r["lead"],1),met(r,"on")["loss"],met(r,"on")["lead"]) for r in big])
print("terminal",[(r["game"][5:],r["depth"],round(r["lead"],1),r["arms"]["on"]["move"],met(r,"on").get("loss")) for r in R if r["arms"]["on"]["kind"]=="terminal"])
print("ON verified lead turns from >=2 to <0:",[(r["game"][5:],r["depth"],r["lead"],met(r,"off").get("lead"),met(r,"on").get("lead"),met(r,"on").get("loss"),r["arms"]["on"]["kind"]) for r in R if r["lead"]>=2 and (met(r,"on").get("lead") or 9)<0])
print("same for OFF:",len([1 for r in R if r["lead"]>=2 and (met(r,"off").get("lead") or 9)<0]))
s=[r["met"][r["best"]]["hp"] for r in R if best(r,"on") and r["best"] in r["met"]];print("still best hp",len(s),{k:sum(a<=h<b for h in s) for k,a,b in(("<50",0,.5),("50-70",.5,.7),("70-90",.7,.9),(">=90",.9,1.1))})
