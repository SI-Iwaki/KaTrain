"""難解＋の実戦ログ（盤面監視つき）から、最善手で終えた手番の理由と、差し替えの設定ごとに替わる手番の数を数える（KataGo 不要・本物の enigma9_natural_pick を使う）。

使い方: PYTHONIOENCODING=utf-8 PYTHONPATH=. python <このファイル> <路数 13|19> <game_*.log> [...]
歯止め（最善手の 9段 humanPolicy 70% 以上なら替えない）・下限 10% を掛けた数。プローブ済みの手だけなので下限寄り。
"""
import os, re, sys, statistics as st, math
from collections import Counter
os.environ["KIVY_NO_ARGS"]="1"
from katrain.core.ai import enigma9_natural_pick
score=re.compile(r"Score (\S+): vloss=(-?[\d.]+) .*? E=(-?[\d.]+) .*?find_hp=([\d.]+) own_hp=([\d.]+)")
leadre=re.compile(r"(?:Spend|Endgame budget): lead[=~](-?[\d.]+)|Underdog: window lead=(-?[\d.]+)")
def blocks(p,tag):
    cur=None
    for ln in open(p,encoding="utf-8",errors="replace"):
        ln=ln.rstrip("\n")
        m=re.match(rf"\[Enigma{tag}Plus\w*\] (.*)",ln)
        if m and m.group(1).startswith("Waiting for regular"):
            if cur: yield cur
            cur=[]
        if cur is not None and (m or ln.startswith("Move generation complete") or "盤面監視" in ln): cur.append(m.group(1) if m else ln)
    if cur: yield cur
tag=sys.argv[1]; T={}; games=0; per=[]
tot=Counter(); sw=Counter(); rates=[]; leads=[]
COMB=[(t,l) for t in (5,7,10,15,20) for l in (1,2,3)]
for p in sys.argv[2:]:
    n=same=0; s=Counter(); kinds=Counter()
    for b in blocks(p,tag):
        txt="\n".join(b)
        n+=1
        m=leadre.search(txt); lead=float(m.group(1) or m.group(2)) if m else None
        d=re.search(r"候補 最善 ([^・\s]+)",txt); pl=re.search(r"盤面監視: (\S+) の(?:候補|難易度)",txt)
        solo=re.search(r"盤面監視: (\S+) の難易度 \S+?（第一感 (\S+) \d+%・他に候補なし）",txt)
        isbest=(bool(d and pl) and pl.group(1)==d.group(1)) or (bool(solo) and solo.group(1)==solo.group(2))
        shown=bool(pl)
        kinds["turns"]+=1; kinds["shown"]+=shown
        if lead is not None and lead>=10: kinds["lead>=10"]+=1
        elif lead is not None and lead>=5: kinds["lead 5-10"]+=1
        opening="Opening handoff" in txt
        won="Best move wins" in txt
        empty=bool(re.search(r"admissible=0\b",txt))
        if isbest:
            same+=1
            kinds["best:"+("opening" if opening else "empty" if empty else "won" if won else "other")+("" if lead is None else " L>=10" if lead>=10 else " L5-10" if lead>=5 else " L<5")]+=1
        if won:
            es=[dict(gtp=g,loss=float(v),e=float(e),find=float(f),own_hp=float(h)) for g,v,e,f,h in score.findall(txt)]
            if not es: continue
            best=es[0]
            if best["own_hp"]>=0.7: kinds["forced"]+=1; continue
            for t,l in COMB:
                if lead is not None and lead>=t and enigma9_natural_pick(es,best["gtp"],l,0.10,trap_e=math.inf): s[(t,l)]+=1
            for l in (0.3,0.5,1.0,2.0):
                if enigma9_natural_pick(es,best["gtp"],l,0.10): s[("mid",l)]+=1
    tot.update(kinds); sw.update(s); games+=1
    per.append((os.path.basename(p),kinds["turns"],kinds["shown"],same,{k:s[k] for k in ((10,2),(7,2),(5,2),(10,3))}))
for x in per: print(x, "%.1f%%"%(100*x[3]/max(1,x[2])))
print("per game:"); 
for k,v in sorted(tot.items()): print(f"  {k:24s}{v/games:6.2f}")
print("match %.1f%%"%(100*sum(x[3] for x in per)/sum(x[2] for x in per)))
for t in (5,7,10,15,20): print(f"  winning lead>={t}: "+"  ".join(f"loss<={l}: {sw[(t,l)]/games:.2f}" for l in (1,2,3)))
print("  mid swap: "+"  ".join(f"<={l}: {sw[('mid',l)]/games:.2f}" for l in (0.3,0.5,1.0,2.0)))
