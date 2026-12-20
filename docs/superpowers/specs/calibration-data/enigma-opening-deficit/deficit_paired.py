"""自己対局の 2 アームを同じ seed の対で比べる（一致率・損・リード。KataGo 不要・標準出力は ASCII のみ）。

使い方: python deficit_paired.py experiments/selfplay/<dir> OFF ON
"""
import json,sys,collections,math,statistics as st,glob,os,re
d=sys.argv[1]; A,B=sys.argv[2:4]
g={(r["arm"],r["seed"]):r for r in map(json.loads,open(d+"/games.jsonl",encoding="utf-8"))}
mv=collections.defaultdict(list)
for m in map(json.loads,open(d+"/moves.jsonl",encoding="utf-8")): mv[(m["arm"],m["seed"])].append(m)
seeds=sorted({k[1] for k in g if k[0]==A}&{k[1] for k in g if k[0]==B})
def ci(x):
    m=st.mean(x); h=1.96*st.stdev(x)/math.sqrt(len(x)); return "%+.2f [%+.2f,%+.2f]"%(m,m-h,m+h)
def rate(k,lo,hi,ai): 
    x=[m["match"] for m in mv[k] if m["is_ai"]==ai and lo<=m["depth"]<hi and not m.get("trailing_pass")]; return 100*sum(x)/len(x) if x else None
def loss(k,lo,hi,ai,th=None):
    x=[max(0,m["loss"]) for m in mv[k] if m["is_ai"]==ai and lo<=m["depth"]<hi]; return (sum(x)/max(1,len(x))) if th is None else sum(v>=th for v in x)
def row(n,f):
    a=[f((A,s)) for s in seeds]; b=[f((B,s)) for s in seeds]; p=[(x,y) for x,y in zip(a,b) if x is not None and y is not None]
    print("%-34s %s %6.2f  %s %6.2f  diff %s n=%d"%(n,A,st.mean(x for x,_ in p),B,st.mean(y for _,y in p),ci([y-x for x,y in p]),len(p)))
for a in (A,B): print(a,collections.Counter((g[(a,s)]["rank"],g[(a,s)]["result"]) for s in seeds))
row("match% all",lambda k:rate(k,0,999,True)); row("match% 4-50",lambda k:rate(k,4,50,True)); row("match% 50+",lambda k:rate(k,50,999,True))
row("opp match%",lambda k:rate(k,0,999,False))
row("own loss/move 4-50",lambda k:loss(k,4,50,True)); row("own loss/move 50+",lambda k:loss(k,50,999,True))
row("opp loss/move 4-50",lambda k:loss(k,4,50,False)); row("opp loss/move 50+",lambda k:loss(k,50,999,False))
row("own moves loss>=3 /game",lambda k:loss(k,0,999,True,3)); row("own moves loss>=5 /game",lambda k:loss(k,0,999,True,5))
row("min lead <=50",lambda k:min(m["lead_before_ai"] for m in mv[k] if m["is_ai"] and m["depth"]<50))
row("lead at 50",lambda k:min((m for m in mv[k] if m["is_ai"]),key=lambda m:abs(m["depth"]-50))["lead_before_ai"])
row("strategy s max",lambda k:max(m.get("strategy_s") or 0 for m in mv[k] if m["is_ai"]))
