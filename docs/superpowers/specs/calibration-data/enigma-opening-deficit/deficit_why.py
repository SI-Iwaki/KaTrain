import re,glob,collections,statistics as st,json,sys
RE=re.compile(r"Deficit: played (\S+) \((\w+), lead ([-\d.]+) -> ([-\d.]+), vloss=([-\d.]+), E=([-\d.]+), find_hp=([-\d.]+), own_hp=([-\d.]+)\)")
for lab in sys.argv[1:] or ('std','book'):
    d=sorted(glob.glob(f'experiments/selfplay/*deficit-{lab}'))[-1]
    mv=collections.defaultdict(list)
    for l in open(d+'/moves.jsonl',encoding='utf-8'):
        r=json.loads(l)
        if r.get('is_ai'): mv[(r['arm'],r['seed'])].append(r)
    real=collections.defaultdict(list); why=collections.Counter(); after=collections.Counter()
    for f in glob.glob(d+'/logs/*.log'):
        a,s,c=f.replace('\\','/').split('/')[-1][:-4].split('_')
        if a=='A': continue
        bl=re.split(r"Waiting for regular analysis",open(f,encoding='utf-8',errors='replace').read())[1:]
        m=sorted(mv[(a,int(s))],key=lambda r:r['depth'])
        # 試作が外れた手番は本体がもう一度待つので、着手時間の行で区切る
        bl=re.split(r"着手決定に",open(f,encoding='utf-8',errors='replace').read())[:-1]
        if len(bl)!=len(m): print('len',f,len(bl),len(m)); continue
        for i,(b,r) in enumerate(zip(bl,m)):
            if r['depth']>=50: continue
            x=RE.search(b)
            if x:
                why[a,'played '+x[2]]+=1
                if i+1<len(m) and r['lead_before_ai'] is not None and m[i+1]['lead_before_ai'] is not None:
                    real[a,x[2]].append((m[i+1]['lead_before_ai']-r['lead_before_ai'],float(x[5]),float(x[6]),float(x[7])))
            else:
                k='hold' if 'Deficit: hold' in b else 'no pick' if 'Deficit: none' in b else 'forced/no natural'
                why[a,k]+=1
                t=re.search(r"\] (Deviate|Gamble|Underdog|Natural): played|(Best move wins|no admissible)|(Opening handoff)",b)
                after[a,k,(t.group(1) or t.group(2) or 'handoff') if t else 'best']+=1
    print('=====',lab); 
    for k in sorted(why): print(k,why[k],'%.1f/game'%(why[k]/9))
    for k in sorted(after): print('   ',k,after[k])
    for k,v in sorted(real.items()): print(k,'n',len(v),'realized lead change to next turn %+.2f (median %+.2f) | loss %.2f E %.2f | dropped>=1: %.0f%%'%(st.mean(x[0] for x in v),st.median(x[0] for x in v),st.mean(x[1] for x in v),st.mean(x[2] for x in v),100*sum(x[0]<=-1 for x in v)/len(v)))
