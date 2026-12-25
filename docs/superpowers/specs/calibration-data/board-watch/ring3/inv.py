"""研究手の在庫: 同じ局面（対称同一視）がほかの対局（同じ2人の組を除く）に n 局以上ある手番。時間は開発側だけ"""
import sys,json,collections,statistics as st
size=int(sys.argv[1]); sys.argv=[sys.argv[0],str(size)]
import io,contextlib
with contextlib.redirect_stdout(io.StringIO()): exec(open(__import__('pathlib').Path(__file__).with_name('peek.py'),encoding='utf-8').read())
N=size
SY=[lambda x,y:(x,y),lambda x,y:(N-1-x,y),lambda x,y:(x,N-1-y),lambda x,y:(N-1-x,N-1-y),lambda x,y:(y,x),lambda x,y:(N-1-y,x),lambda x,y:(y,N-1-x),lambda x,y:(N-1-y,N-1-x)]
def key(m): # 石の配置（取りの無い序盤だけなので手順でなく集合で同一視）
    return min(tuple(sorted((f(*p),i%2) for i,p in enumerate(m))) for f in SY)
seen=collections.defaultdict(set)
for i,g in G.items():
    for p in range(0,min(40,len(g['moves']))):
        if None in g['moves'][:p]: break
        seen[key(g['moves'][:p])].add(i)
def n_other(i,p): 
    g=G[i]
    return sum(1 for j in seen[key(g['moves'][:p])] if j!=i and set(G[j]['ids'])!=set(g['ids']))
print(size,'games',len(G),'players',len({x for g in G.values() for x in g['ids']}))
tot=collections.Counter(); rep=collections.Counter(); rep2=collections.Counter()
for i,g in G.items():
    for p in range(4,min(40,len(g['moves']))):
        if None in g['moves'][:p]: break
        b=p if p<12 else 12+(p-12)//6*6
        n=n_other(i,p); tot[b]+=1; rep[b]+=n>=5; rep2[b]+=n>=2
print('ply: turns / >=5 / >=2 other games'); print(' '.join(f'{b}:{tot[b]}/{rep[b]}/{rep2[b]}' for b in sorted(tot)))
for x in X: x['n']=n_other(x['gi'],x['p']) if x['p']<40 else 0
S=[x for x in Y if x['n']>=5]; print('dev fit rows with n>=5:',len(S),'games',len({x['gi'] for x in S}),'distinct positions',len({key(G[x['gi']]['moves'][:x['p']]) for x in S}))
for lab,f in (('familiar n>=5',lambda x:x['n']>=5),('1-4',lambda x:1<=x['n']<5),('novel 0',lambda x:x['n']==0)):
    show('ply4-13 '+lab,[x for x in Y if x['p']<14 and f(x)])
    show('  of which non-trivial (top_hp<.6)',[x for x in Y if x['p']<14 and f(x) and x['th']<.6])
    show('  of which E>=.7',[x for x in Y if x['p']<14 and f(x) and x['E']>=.7])
