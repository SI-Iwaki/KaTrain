import sys,io,contextlib
size=int(sys.argv[1])
with contextlib.redirect_stdout(io.StringIO()): exec(open(__import__('pathlib').Path(__file__).with_name('peek.py'),encoding='utf-8').read())
def cell(S): return f"{sum(x['r']>=2 for x in S)/len(S):4.0%}/{st.median(x['r'] for x in S):.2f}/n{len(S)}" if len(S)>=15 else f'   -   n{len(S)}'
print(size,'rows: top_hp band; cols: E 0-.3 | .3-.7 | .7-1.5 | 1.5+   (long rate / r med / n)')
for a,b in ((0,.32),(.32,.45),(.45,.6),(.6,.8),(.8,1.01)): print(f'  th {a}-{b}: '+' | '.join(cell([x for x in Y if a<=x['th']<b and c<=x['E']<d]) for c,d in ((0,.3),(.3,.7),(.7,1.5),(1.5,99))))
print('  act hp <.04 vs >=.04 within top_hp band'); 
for a,b in ((0,.45),(.45,.6),(.6,1.01)): print(f'  th {a}-{b}: '+' | '.join(cell([x for x in Y if a<=x['th']<b and f(x)]) for f in (lambda x:x['ha']<.04,lambda x:x['ha']>=.04)))
print('  distance within top_hp .45-.8: '+' | '.join(cell([x for x in Y if .45<=x['th']<.8 and x['d'] is not None and c<=x['d']<=d]) for c,d in ((1,1),(2,2),(3,4),(5,20))))
def boot(f,g,B=300):
    ids=sorted({(x['gi'],x['side']) for x in Y},key=str); by=collections.defaultdict(list)
    for x in Y: by[(x['gi'],x['side'])].append(x)
    o=[]
    for _ in range(B):
        S=[x for i in random.choices(ids,k=len(ids)) for x in by[i]]; o.append(auc(S,f,lambda x:x['r']>=2)-auc(S,g,lambda x:x['r']>=2))
    o.sort(); return o[int(.025*B)],o[int(.975*B)]
print('  AUC(1-top_hp)-AUC(E):',round(auc(Y,lambda x:-x['th'],lambda x:x['r']>=2)-auc(Y,lambda x:x['E'],lambda x:x['r']>=2),3),'95%',[round(v,3) for v in boot(lambda x:-x['th'],lambda x:x['E'])])
ov=lambda f,k:(lambda S:f"n={len(S)} ({len(S)/len(Y):.0%}) long={sum(x['r']>=2 for x in S)/len(S):.0%} fast={sum(x['r']<=1 for x in S)/len(S):.0%}")([x for x in Y if f(x)])
print('  rule E>=1.5      ',ov(lambda x:x['E']>=1.5,0)); print('  rule th<.45      ',ov(lambda x:x['th']<.45,0)); print('  rule th<.32      ',ov(lambda x:x['th']<.32,0)); print('  rule th<.45&E>=.3',ov(lambda x:x['th']<.45 and x['E']>=.3,0)); print('  rule obv now     ',ov(lambda x:kind(x)=='obv',0)); print('  rule th>=.8      ',ov(lambda x:x['th']>=.8,0)); print('  rule act=top>=.8 ',ov(lambda x:x['th']>=.8 and x['act']==x['top'],0)); print('  rule th>=.7      ',ov(lambda x:x['th']>=.7,0))
