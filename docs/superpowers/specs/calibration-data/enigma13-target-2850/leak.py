"""負けているヨセで 1 目以上損した AI の手を、その手のログ行つきで出す / 相手の失敗数 / 31-80 手の互角以上の鋭い罠"""
import collections, glob, json, os, re, sys
S=collections.defaultdict(collections.Counter); keys=None
for d in sys.argv[1:]:
    for l in open(d+"/games.jsonl",encoding="utf8"):
        r=json.loads(l); o=r["opponent_stats"]; c=S[r["arm"]]
        for k in("fallbacks","humansl_errors","illegal_redraws"): c[k]+=o[k]
        c["hp_audit_errors"]+=r["hp_audit_errors"]; c["shadow"]+=r["shadow_errors"]; c["error"]+=bool(r["error"]); c["n"]+=1
    M=collections.defaultdict(dict)
    for l in open(d+"/moves.jsonl",encoding="utf8"):
        r=json.loads(l); keys=keys or list(r); M[(r["arm"],r["seed"])][r["depth"]]=r
    for g in glob.glob(d+"/logs/*.log"):
        a,s,_=os.path.basename(g).rsplit("_",2); L=open(g,encoding="utf8",errors="replace").read().splitlines()
        ds=[int(x) for l in L for x in re.findall(r"Endgame check: depth=(\d+) .*-> yose",l)]
        if not ds: continue
        for p,r in sorted(M[(a,int(s))].items()):
            if p<=min(ds) or not r["is_ai"] or r["trailing_pass"]: continue
            if (r["lead_before_ai"] or 0)<-2 and (r["loss"] or 0)>=1:
                print("LEAK",a,s,"depth",p,"lead",r["lead_before_ai"],"loss",r["loss"])
                i=[j for j,l in enumerate(L) if re.search(rf"depth={p-1}\b",l)]
                for l in L[i[0]:i[0]+14] if i else []: print("    ",l[:260])
for a,c in S.items(): print(a,dict(c))
print(keys)
