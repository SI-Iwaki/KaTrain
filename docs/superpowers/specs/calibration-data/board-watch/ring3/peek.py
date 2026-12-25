"""既存データの開発側（対局の半分）だけで、指標と考慮時間の関係を見る。検証側は局数以外を読まない。名前は出さない"""
import json,sys,hashlib,collections,math,statistics as st,random
import pathlib
HERE=pathlib.Path(__file__).resolve().parent; R=str(HERE.parents[5]/'experiments'/'selfplay').replace(chr(92),'/')+'/'
size=int(sys.argv[1])
if size==13:
    sys.path.insert(0,R+'e13q'); import lib13 as Q; FIT=R+'e13q/quest/fit.jsonl'; G={g['gid']:g for g in Q.games()}; TC,INC=300,3
else:
    sys.path.insert(0,R+'e9v3'); import quest_lib as Q; FIT=R+'e9v3/quest/oppfit.jsonl'; TC,INC=180,1
    src=open(R+'e9v3/opp_fit.py',encoding='utf-8').read()
    G=None
def dev(gid): return int(hashlib.sha1(('ring3-%s'%gid).encode()).hexdigest(),16)%2==0
if size==9:
    L=[g for g in Q.games()]; 
    import re
    print([l for l in src.splitlines() if 'games()' in l][:3])
    G=dict(enumerate([g for g in L if g['win'] and min(g['R'])>=1900])) if 'min(g[' in src else dict(enumerate(L))
rows=[json.loads(l) for l in open(FIT)]
print('games',len(G),'fit',len(rows),'fit games',len({str(r['id'][0]) for r in rows}))
bad=0;X=[]
for r in rows:
    gi,p=r['id']
    if not dev(gi) or gi not in G: continue
    g=G[gi]
    if Q.gtp(g['moves'][p])!=r['act']: bad+=1; continue
    t=g['times'][p]; side=p%2
    used=sum(g['times'][q] for q in range(side,p,2)); rem=TC+INC*(p//2)-used
    early=[g['times'][q] for q in range(side,len(g['moves']),2) if q>=2]
    med=max(.5,st.median(early))
    hp=dict(r['H']['rank_9d']); pro=dict(r['H']['proyear_2023'])
    v=r['val']; allv={**r['ext'],**v}; best=max(v.values())
    C=sum(hp.get(m,0) for m in v); Ecur=sum(hp.get(m,0)*min(8,max(0,best-x)) for m,x in v.items())/C if C>0 else 0
    Ca=sum(hp.get(m,0) for m in allv); Efull=sum(hp.get(m,0)*min(8,max(0,best-x)) for m,x in allv.items())/Ca if Ca>0 else 0
    pas=hp.get('pass',0); U=max(0,1-pas-C)
    Ecorr=(Ecur*C+U*(2.5 if size==13 else 2.0))/max(1e-6,C+U)
    board={m:q for m,q in hp.items() if m!='pass'}
    if not board: continue
    top=max(board,key=board.get); th=board[top]
    ent=-sum(q*math.log(q) for q in board.values() if q>0)
    gaps=sorted(best-x for m,x in v.items() if m!=r['best']); gap=gaps[0] if gaps else None
    prev=g['moves'][p-1]; cur=g['moves'][p]
    d=max(abs(prev[0]-cur[0]),abs(prev[1]-cur[1])) if prev and cur else None
    X.append(dict(gi=gi,p=p,t=t,rem=rem,med=med,r=t/med,lr=math.log((t+.3)/(med+.3)),E=Ecur,Ef=Efull,Ec=Ecorr,U=U,C=C,top=top,th=th,ent=ent,gap=gap,best=r['best'],act=r['act'],ha=hp.get(r['act'],0),hpro=pro.get(r['act'],0),d=d,lead=r['lead'],ext={m:best-x for m,x in r['ext'].items()},hp=hp,pro=pro,R=r['R'],side=side,loss=max(0,best-allv.get(r['act'],best)) if r['act'] in allv else None))
print('dev rows',len(X),'games',len({x['gi'] for x in X}),'act mismatch',bad)
def kind(x,e='E',thr=1.5):
    if x[e]>=thr: return 'hard'
    if x['top']==x['best'] and x['th']>=.8 and (x['gap'] is None or x['gap']>=1): return 'obv'
    return 'norm'
def q(a,f): a=sorted(a); return a[min(len(a)-1,int(f*len(a)))]
def show(lab,S):
    if len(S)<10: print(f'  {lab}: n={len(S)}'); return
    print(f"  {lab}: n={len(S)} ({len(S)/len(Y):.0%}) t med={st.median(x['t'] for x in S):.1f}s r med={st.median(x['r'] for x in S):.2f} r<=1: {sum(x['r']<=1 for x in S)/len(S):.0%} r>=2: {sum(x['r']>=2 for x in S)/len(S):.0%}")
def rank(a):
    o=sorted(range(len(a)),key=lambda i:a[i]); r=[0]*len(a); i=0
    while i<len(o):
        j=i
        while j+1<len(o) and a[o[j+1]]==a[o[i]]: j+=1
        for k in range(i,j+1): r[o[k]]=(i+j)/2
        i=j+1
    return r
def corr(a,b):
    ma,mb=sum(a)/len(a),sum(b)/len(b); sa=math.sqrt(sum((x-ma)**2 for x in a)); sb=math.sqrt(sum((x-mb)**2 for x in b)); return sum((x-ma)*(y-mb) for x,y in zip(a,b))/(sa*sb) if sa*sb else 0
def auc(S,f,lab):
    P=[f(x) for x in S if lab(x)]; N=[f(x) for x in S if not lab(x)]; r=rank(P+N); return (sum(r[:len(P)])-len(P)*(len(P)-1)/2)/(len(P)*len(N))
remmin=60 if size==13 else 40
Y=[x for x in X if x['rem']>=remmin and x['p']>=4]
print(f'rem>={remmin}s: {len(Y)}  long(r>=2) base {sum(x["r"]>=2 for x in Y)/len(Y):.0%}')
print('[A] current kinds');  [show(k,[x for x in Y if kind(x)==k]) for k in ('obv','norm','hard')]
print('[A2] E bands');       [show(f'E {a}-{b}',[x for x in Y if a<=x['E']<b]) for a,b in ((0,.1),(.1,.3),(.3,.7),(.7,1.2),(1.2,1.5),(1.5,2.5),(2.5,9))]
print('[B] act hp bands');   [show(f'hp {a}-{b}',[x for x in Y if a<=x['ha']<b]) for a,b in ((0,.01),(.01,.04),(.04,.1),(.1,.3),(.3,.6),(.6,.8),(.8,1.01))]
print('[C] top_hp bands');   [show(f'th {a}-{b}',[x for x in Y if a<=x['th']<b]) for a,b in ((0,.32),(.32,.45),(.45,.6),(.6,.7),(.7,.8),(.8,.9),(.9,1.01))]
print('[D] distance');       [show(f'd {a}-{b}',[x for x in Y if x['d'] is not None and a<=x['d']<=b]) for a,b in ((1,1),(2,2),(3,4),(5,20))]
print('[D2] ply');           [show(f'ply {a}-{b}',[x for x in Y if a<=x['p']<b]) for a,b in ((4,8),(8,14),(14,24),(24,40),(40,60),(60,200))]
fs={'E':lambda x:x['E'],'E_corr':lambda x:x['Ec'],'E_ext':lambda x:x['Ef'],'1-top_hp':lambda x:-x['th'],'entropy':lambda x:x['ent'],'1-hp_act':lambda x:-x['ha'],'dist':lambda x:x['d'] or 0,'U':lambda x:x['U'],'-gap':lambda x:-(x['gap'] if x['gap'] is not None else 9)}
print('[F] spearman(lr), AUC r>=2')
for n,f in fs.items(): print(f'  {n:9s} rho={corr(rank([f(x) for x in Y]),rank([x["lr"] for x in Y])):+.3f} AUC={auc(Y,f,lambda x:x["r"]>=2):.3f}  ply-band rho '+' '.join(f'{corr(rank([f(x) for x in S]),rank([x["lr"] for x in S])):+.2f}' for S in ([x for x in Y if a<=x['p']<b] for a,b in ((4,14),(14,24),(24,40),(40,60),(60,200))) if len(S)>30))
print('[G] U (unexplored mass)',{f'p{int(100*f)}':round(q([x['U'] for x in X],f),3) for f in (.5,.8,.9,.95,.99)},'U>=.3:',f"{sum(x['U']>=.3 for x in X)/len(X):.1%}",'top not in val:',f"{sum(x['top'] in x['ext'] for x in X)/len(X):.1%}")
e=[(l,x['hp'].get(m,0)) for x in X for m,l in x['ext'].items() if x['hp'].get(m,0)>=.03]; ls=[max(0,a) for a,_ in e]
print('    loss of unexplored moves hp>=3%: n',len(ls),'p10/25/50/75/90',[round(q(ls,f),2) for f in (.1,.25,.5,.75,.9)],'mean cap8',round(sum(min(8,a) for a in ls)/len(ls),2))
print('    kind changes hard: E>=1.5',f"{sum(x['E']>=1.5 for x in Y)/len(Y):.0%}",'E_corr',f"{sum(x['Ec']>=1.5 for x in Y)/len(Y):.0%}",'E_ext',f"{sum(x['Ef']>=1.5 for x in Y)/len(Y):.0%}",'E>=1.2',f"{sum(x['E']>=1.2 for x in Y)/len(Y):.0%}", 'Ec>=1.2',f"{sum(x['Ec']>=1.2 for x in Y)/len(Y):.0%}")
A=[x for x in Y if x['E']<1.5 and x['Ef']>=1.5]; show('normal->hard by true loss',A); show('normal->hard by E_corr',[x for x in Y if x['E']<1.5 and x['Ec']>=1.5])
ll=lambda k:sum(math.log(max(.002,x[k])) for x in X)/len(X)
print('[H] logloss of human act 9d',round(-ll('ha'),3),'pro2023',round(-ll('hpro'),3),'| |pro-9d| of act p50/p90',[round(q([abs(x['ha']-x['hpro']) for x in X],f),3) for f in (.5,.9)],'pro-9d>=.2:',f"{sum(x['hpro']-x['ha']>=.2 for x in X)/len(X):.1%}")
sl=[x for x in Y if x['th']>=.8 and x['E']>=1.5 and x['top']==x['best']]; show('slip guard zone: top=best hp>=.8 E>=1.5',sl)
sp=[x for x in Y if x['th']<(.32 if size==13 else .38) and x['E']<1.5]; show('H3 split',sp)
random.seed(1)
