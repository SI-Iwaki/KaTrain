import json,sys,statistics as st
d=json.load(open(sys.argv[1])); G=len(d)
def run(minhp,maxfind,mine,key,lo=0,hi=50,minloss=.5,maxloss=6,forced=.7,D=5):
    ps=[]
    for g in d:
        for t in g['turns']:
            if not lo<=t['depth']<hi: continue
            b=next((r for r in t['rows'] if r['m']==t['best']),None)
            if not b or b['hp']>=forced: continue
            q=[r for r in t['rows'] if r['m']!=t['best'] and r['hp']>=minhp and r['find']<=maxfind and r['e']>=mine and minloss<=r['loss']<=maxloss and r['lead']>=-D]
            if q: ps.append((max(q,key=key),t,g))
    n=len(ps)
    if not n: return 'none'
    return 'fires/game %.1f  loss/game %.1f  E/game %.1f | per fire loss %.2f E %.2f find %.2f hp %.2f behind-if-answered %.0f%%'%(n/G,sum(p['loss'] for p,_,_ in ps)/G,sum(p['e'] for p,_,_ in ps)/G,st.mean(p['loss'] for p,_,_ in ps),st.mean(p['e'] for p,_,_ in ps),st.mean(p['find'] for p,_,_ in ps),st.median(p['hp'] for p,_,_ in ps),100*sum(p['lead']<0 for p,_,_ in ps)/n)
for hp in (.1,.05,.03):
  for f,e in ((1,0),(.5,.5),(.25,.5)):
    for nm,k in (('maxE',lambda r:r['e']),('maxloss',lambda r:r['loss']),('E-loss',lambda r:r['e']-r['loss'])):
        print('hp>=%.2f find<=%.2f E>=%.1f %-7s'%(hp,f,e,nm),run(hp,f,e,k))
# 序盤0-20の「定石外し」候補: hp>=.05 で損<=1 の最善以外
for lo,hi in ((0,12),(12,20),(20,30),(30,40),(40,50)):
    print(lo,hi,run(.05,1,0,lambda r:r['loss'],lo,hi,.3,6))
print('--- Q')
def q(minhp,hardhp,maxloss,w,trap,lo=4,hi=50,D=5):
    ps=[]
    for g in d:
        for t in g['turns']:
            if not lo<=t['depth']<hi: continue
            b=next((r for r in t['rows'] if r['m']==t['best']),None)
            if not b or b['hp']>=.7 or b['e']>=trap: continue
            ok=[r for r in t['rows'] if r['m']!=t['best'] and (r['hp']>=minhp or (r['hp']>=hardhp and r['find']<=.5 and r['e']>=max(.5,.3*r['loss'],b['e']))) and .3<=r['loss']<=maxloss and r['lead']>=-D]
            if ok: ps.append(max(ok,key=lambda r:r['loss']+w*r['e']))
    n=len(ps)
    return 'fires %.1f loss/game %.1f E/game %.1f net %.1f | loss %.2f max %.1f E %.2f find %.2f hp med %.2f hp<.1 %.0f%%'%(n/G,sum(p['loss'] for p in ps)/G,sum(p['e'] for p in ps)/G,sum(p['loss']-p['e'] for p in ps)/G,st.mean(p['loss'] for p in ps),max(p['loss'] for p in ps),st.mean(p['e'] for p in ps),st.mean(p['find'] for p in ps),st.median(p['hp'] for p in ps),100*sum(p['hp']<.1 for p in ps)/n)
for a in ((.1,.1),(.1,.05),(.05,.05)):
    for ml in (4,6):
        for w in (0,.5,1):
            for tr in (1,99): print(a,'maxloss',ml,'w',w,'trap<',tr,q(*a,ml,w,tr))
