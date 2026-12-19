"""「序盤の劣勢」の選び方の比較（rule_selfplay.py の出力）: 損 3 目以上の手の数・最も低いリード・一致率・見送りの割合を、OLD との同じ seed の差で出す（KataGo 不要）。

使い方: python rule_compare.py experiments/selfplay/<dir> [<dir> ...]（アーム名が重ならない実行をまとめて読む。OLD が要る）
"""
import collections, glob, json, re, statistics as st, sys

G, M, R = {}, collections.defaultdict(list), collections.defaultdict(list)
LOGS = {}
for d in sys.argv[1:]:
    for g in map(json.loads, open(d + "/games.jsonl", encoding="utf-8")):
        G[(g["arm"], g["seed"])] = g
        LOGS[(g["arm"], g["seed"])] = glob.glob(f"{d}/logs/{g['arm']}_{g['seed']}_*.log")[0]
    for r in map(json.loads, open(d + "/moves.jsonl", encoding="utf-8")):
        M[(r["arm"], r["seed"])].append(r)
X = re.compile(r"played (\S+) .*vloss=([-0-9.]+), E=([0-9.]+), find_hp=([0-9.]+), own_hp=([0-9.]+)\) instead of (\S+) \(hp ([0-9.]+), E=([0-9.]+)")
pos = lambda xs: sum(max(0, r["loss"]) for r in xs)
for k, ms in sorted(M.items()):
    ai = [r for r in ms if r["is_ai"] and r.get("loss") is not None]
    op = [r for r in ms if not r["is_ai"] and r.get("loss") is not None]
    w = [r for r in ai if 4 <= r["depth"] < 110]
    log = open(LOGS[k], encoding="utf-8", errors="replace").read()
    P = [(float(m[2]), float(m[5])) for m in X.finditer(log)]
    L = [r["lead_before_ai"] for r in ai]
    R[k[0]].append(dict(
        seed=k[1], rank=G[k]["rank"], res=G[k]["result"], fires=len(P), rare=sum(h < 0.1 for _, h in P), big=sum(v > 6 for v, _ in P),
        bighp=min([h for v, h in P if v > 6], default=None), ownl=pos(w), all3=sum(r["loss"] >= 3 for r in ai), maxl=max(r["loss"] for r in w),
        top1=100 * st.mean(r["match"] for r in ai), low=min(L), opp50=pos([r for r in op if r["depth"] <= 50]),
        forced=log.count("near-forced 9d move"), dec=len(re.findall(r"\] Deficit: (?:none|played)", log)),
    ))
ks = ["fires", "rare", "big", "ownl", "all3", "maxl", "top1", "low", "opp50"]
arms = [a for a in ("OLD", "NEW", "TRAP", "CAP", "CAPTRAP") if a in R]
print("arm     rank     n " + " ".join(f"{k:>6s}" for k in ks) + "  >-3 <=-3 <=-5 <=-10 <=-20 wins forced%")
for a in arms:
    for rk in ("rank_5d", "rank_9d", None):
        x = [r for r in R[a] if rk in (None, r["rank"])]
        print(f"{a:7s} {rk or 'all':8s}{len(x):2d} " + " ".join(f"{st.mean(r[k] for r in x):6.1f}" for k in ks)
              + f"  {sum(r['low'] > -3 for r in x):3d}" + "".join(f" {sum(r['low'] <= -c for r in x):4d}" for c in (3, 5, 10, 20))
              + f" {sum(r['res'] == 'win' for r in x):4d}  {100 * sum(r['forced'] for r in x) / sum(r['dec'] for r in x):3.0f}%")
base = {r["seed"]: r for r in R["OLD"]}
for a in arms[1:]:
    print(f"{a:7s} - OLD: " + "  ".join(f"{k} {st.mean(df):+.1f}+-{st.stdev(df) / len(df) ** 0.5:.1f}" for k in ("fires", "ownl", "all3", "top1", "low") for df in [[r[k] - base[r["seed"]][k] for r in R[a]]]))
print("lowest 9d policy among moves losing > 6:", {a: min([r["bighp"] for r in R[a] if r["bighp"] is not None], default=None) for a in arms})
