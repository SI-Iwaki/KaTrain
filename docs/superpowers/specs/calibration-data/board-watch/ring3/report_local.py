"""local_probe.jsonl の集計"""
import collections, json, random
from pathlib import Path
D = Path(__file__).resolve().parents[6] / "experiments/selfplay/ring3"; R = [json.loads(l) for l in open(D / "local_probe.jsonl")]
NG = {"real": 13, "self-new": 20, "self-old": 62, "human": 36}; random.seed(1)
def gap(k, base, lo, d=0.2, ratio=3): return lambda r: r[k + "rank_9d"] is not None and r[k + base] is not None and r[k + "rank_9d"] >= lo and r[k + "rank_9d"] - r[k + base] >= d and r[k + "rank_9d"] >= ratio * r[k + base]
RULES = {}
for b in ("rank_2d", "preaz_9d"): RULES[f"plan: 9d>=.25,-{b}>=.2,x3"] = gap("hp_", b, 0.25); RULES[f"plan + Y {b}"] = (lambda f: lambda r: f(r) and r["Y"])(gap("hp_", b, 0.25))
for b in ("rank_2d", "rank_3k", "preaz_9d"): RULES[f"Y + local 9d-{b}>=.2"] = (lambda f: lambda r: f(r) and r["Y"])(gap("loc_", b, 0.25, 0.2, 1))
RULES["Y + (local 2d or 3k gap>=.2)"] = lambda r: RULES["Y + local 9d-rank_2d>=.2"](r) or RULES["Y + local 9d-rank_3k>=.2"](r)
RULES["Y + local 2d<.40, 9d>=.40"] = lambda r: r["Y"] and r["loc_rank_2d"] is not None and r["loc_rank_2d"] < .4 and (r["loc_rank_9d"] or 0) >= .4
ok = lambda r: r["i"] >= 6 and r.get("loss") is not None and r["loss"] <= 0.8
print(f"{'rule (per game)':32s}", *(f"{s:>24s}" for s in NG), "  (self-old/human: Y turns only)")
for lab, f in RULES.items():
    o = []
    for s in NG:
        c = collections.Counter(r["gid"] for r in R if r["src"] == s and ok(r) and f(r)); a = list(c.values()) + [0] * (NG[s] - len(c)); b = sorted(sum(random.choices(a, k=len(a))) / len(a) for _ in range(500))
        o.append(f"{sum(a)/len(a):5.2f} [{b[12]:.2f},{b[487]:.2f}] 0:{a.count(0)/len(a):4.0%}" if lab.startswith(("Y", "plan + Y")) or s in ("real", "self-new") else "-")
    print(f"{lab:32s}", *(f"{x:>24s}" for x in o))
for s in ("real", "self-new"):
    print(s, "examples")
    for r in [r for r in R if r["src"] == s and ok(r) and (RULES["Y + (local 2d or 3k gap>=.2)"](r) or RULES["plan: 9d>=.25,-rank_2d>=.2,x3"](r))][:14]:
        print("  ", r["gid"][-26:], "ply", r["i"] + 1, r["mv"], "stones", r["k"], f"freq {r['n']}/{r['tot']} loss {r['loss']} | board 9d {r['hp_rank_9d']:.2f} 2d {r['hp_rank_2d']:.2f} 3k {r['hp_rank_3k']:.2f} | corner 9d {r['loc_rank_9d']} 2d {r['loc_rank_2d']} 3k {r['loc_rank_3k']}")
