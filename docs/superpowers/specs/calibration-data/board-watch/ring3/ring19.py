import re,os,glob,collections
from concurrent.futures import ThreadPoolExecutor
fs=[f for f in glob.glob(os.path.expanduser('~/.katrain/logs/game_2026122*.log'))]
def one(f):
    out=[];score={};head='';route=None;ply=0;n19=False
    for l in open(f,encoding='utf-8',errors='replace'):
        if l.startswith('Sending') or l.startswith('['+'0'): 
            if '"boardXSize": 19' in l and re.search(r'"priority": 1\d{3}[,}]',l): n19=True
            continue
        m=re.match(r'\[Enigma19PlusStrategy\] Score (\S+): .*?own_hp=([\d.]+)',l)
        if m: score[m[1]]=float(m[2]); continue
        m=re.match(r'\[Enigma19PlusStrategy\] (\w+): played (\S+) ',l)
        if m:
            route=(m[1],m[2]); h=re.search(r'own_hp=([\d.]+)',l)
            if h: score[m[2]]=float(h[1])
            continue
        m=re.match(r'盤面監視: (\S+) の難易度 (\S+?)（(?:9段の期待損失 ([\d.]+)目・)?第一感 (\S+) (\d+)%',l)
        if m:
            mv,k,e,top,hp=m[1],m[2],m[3],m[4],int(m[5])/100; ply+=1
            own=hp if mv==top else score.get(mv); 
            out.append(dict(f=f,i=ply,mv=mv,k={'普通':'norm','明らか':'obv','難解':'hard','速着手':'obv','長考手':'hard'}[k],E=float(e) if e else None,top=hp,own=own,mv_top=mv==top,ub=min(hp,1-hp),route=route[0] if route and route[1]==mv else 'best/other')); score={};route=None
    return out if n19 else []
with ThreadPoolExecutor(8) as ex: A=[x for r in ex.map(one,fs) for x in r]
n=len(A); print('19x19 AI turns',n,'games',len({x['f'] for x in A}))
print('kinds',{k:round(v/n,3) for k,v in collections.Counter(x['k'] for x in A).items()})
print('routes',collections.Counter(x['route'] for x in A).most_common(10))
print('own_hp known',sum(x['own'] is not None for x in A))
rare=[x for x in A if (x['own'] if x['own'] is not None else 1)<.04]; print('rare own_hp<4% (known only):',len(rare),f'{len(rare)/n:.0%}','of which now norm',sum(x['k']=='norm' for x in rare),'obv',sum(x['k']=='obv' for x in rare))
for th in (.28,.32,.45): s=[x for x in A if x['top']<th]; print(f'top_hp<{th}: {len(s)/n:.0%}, not hard now {sum(x["k"]!="hard" for x in s)/n:.0%}')
red=[x for x in A if x['k']=='hard' or (x['own'] is not None and x['own']<.04) or x['top']<.28]; print('red under proposal (E>=1.5 kept) >=',f'{len(red)/n:.0%}')
E18=[x for x in A if x['E'] is not None and x['E']>=1.8]; print('E>=1.8',f'{len(E18)/n:.0%}')
for a,b in ((1,8),(8,16),(16,30),(30,60),(60,200)):
    s=[x for x in A if a<=x['i']<b]; print(f'AI turn {a}-{b-1}: n={len(s)}',{k:f'{sum(x["k"]==k for x in s)/max(1,len(s)):.0%}' for k in ('obv','norm','hard')},'top_hp<.45',f'{sum(x["top"]<.45 for x in s)/max(1,len(s)):.0%}','rare',f'{sum((x["own"] if x["own"] is not None else 1)<.04 for x in s)/max(1,len(s)):.0%}')
H=lambda x:x['top']<.45 and (x['E'] is None or x['E']>=.3)
RR=lambda x:x['own'] is not None and x['own']<.04
OB=lambda x:x['mv_top'] and x['top']>=.8
print('new hard (top_hp<.45 & E>=.3)',f"{sum(map(H,A))/n:.0%}",'| + rare choice',f"{sum(H(x) or RR(x) for x in A)/n:.0%}",'| new obvious (chosen=1st instinct, hp>=.8)',f"{sum(map(OB,A))/n:.0%}")
print('E>=1.5 but top_hp>=.6',f"{sum((x['E'] or 0)>=1.5 and x['top']>=.6 for x in A)/n:.0%}")
for a,b in ((1,8),(8,16),(16,30),(30,60),(60,200)):
    s=[x for x in A if a<=x['i']<b]; print(f'AI turn {a}-{b-1}: new hard {sum(map(H,s))/len(s):.0%} +rare {sum(H(x) or RR(x) for x in s)/len(s):.0%} new obvious {sum(map(OB,s))/len(s):.0%}')
