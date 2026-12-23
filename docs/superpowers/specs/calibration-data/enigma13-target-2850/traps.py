"""手数帯・形勢別の鋭い罠（E>=1 かつ find_hp<=25%）の割合と、直後の相手の損。usage: traps.py <run-dir>..."""
import json,sys,collections,glob,re,os
S=collections.defaultdict(lambda:[0,0,0,0,0.]); N=collections.defaultdict(set)
for d in sys.argv[1:]:
    M=collections.defaultdict(dict)
    for l in open(d+'/moves.jsonl',encoding='utf8'):
        r=json.loads(l); M[r['arm'],r['seed']][r['depth']]=r
    for f in glob.glob(d+'/logs/*.log'):
        a,s,_=os.path.basename(f).rsplit('_',2); k=(a,int(s)); tr={}; N[a].add(s)
        for l in open(f,encoding='utf8',errors='replace'):
            m=re.search(r': played (\S+) .*?\bE=(-?[\d.]+).*?find_hp=([\d.]+)',l.split(' instead of ')[0])
            if m: tr.setdefault(m[1],[]).append((float(m[2]),float(m[3])))
        for p,r in M[k].items():
            if not r['is_ai'] or r['trailing_pass']: continue
            x=r['lead_before_ai'] or 0
            b=('01-30' if p<=30 else '31-80' if p<=80 else '81+','behind' if x<-2 else 'even/ahead')
            t=tr.get(r['move']); sh=0
            if t: e,h=t.pop(0); sh=e>=1 and h<=.25
            q=M[k].get(p+1); v=S[a,b]; v[0]+=1; v[1]+=sh
            if sh and q: v[2]+=1; v[3]+=(q['loss'] or 0)>=2; v[4]+=(q['loss'] or 0)
for (a,b),v in sorted(S.items()): print(a,*b,'n',v[0],'sharp %d%%'%(100*v[1]/v[0]),'| opp loss after %.2f >=2 %d%%'%(v[4]/max(1,v[2]),100*v[3]/max(1,v[2])))
for a in N:
    V=[v for (x,_),v in S.items() if x==a]; n=len(N[a]); print(a,'games',n,'sharp/game %.1f fooled/game %.2f'%(sum(v[1] for v in V)/n,sum(v[3] for v in V)/n))
