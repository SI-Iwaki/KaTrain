"""y_probe.jsonl から研究手の条件ごとの 1 局あたりの数。Y（よく出る）＋ X（素では難しい）＋ 損 0.8 目以内。対局ごとの再標本で 95%"""
import collections, json, random, statistics as st
from pathlib import Path
D = Path(__file__).resolve().parents[6] / "experiments/selfplay/ring3"
R = [json.loads(l) for l in open(D / "y_probe.jsonl")]
NG = {"real": 13, "self-new": 20, "self-old": 62, "human": len({r["gid"] for r in R if r["src"] == "human"})}
q = lambda a, f: sorted(a)[min(len(a) - 1, int(f * len(a)))]
for s in NG:
    x = [r for r in R if r["src"] == s]
    print(s, "games", NG[s], "Y", len(x), "| p25/50/75:", *(f"{k} {q([r[k] for r in x],.25):.2f}/{q([r[k] for r in x],.5):.2f}/{q([r[k] for r in x],.75):.2f} " for k in ("hp_rank_9d", "hp_rank_2d", "hp_rank_3k", "hp_preaz_9d", "E_rank_2d")), "loss<=.8", f"{sum(r['loss'] is not None and r['loss']<=.8 for r in x)/len(x):.0%}")
ok = lambda r: r["loss"] is not None and r["loss"] <= 0.8 and r["i"] >= 6
RULES = {
    "Y + loss<=.8 (ply>=6)": lambda r: True,
    "A: 2d hp<.40": lambda r: r["hp_rank_2d"] < 0.40,
    "B: 2d hp<.25": lambda r: r["hp_rank_2d"] < 0.25,
    "C: 9d-2d>=.20": lambda r: r["hp_rank_9d"] - r["hp_rank_2d"] >= 0.20,
    "D: 9d-3k>=.20": lambda r: r["hp_rank_9d"] - r["hp_rank_3k"] >= 0.20,
    "E: 9d-preaz>=.20": lambda r: r["hp_rank_9d"] - r["hp_preaz_9d"] >= 0.20,
    "F: E_2d>=.8": lambda r: r["E_rank_2d"] >= 0.8,
    "G: E_2d>=.5 & 2d hp<.6": lambda r: r["E_rank_2d"] >= 0.5 and r["hp_rank_2d"] < 0.6,
    "H: 2d hp<.40 & 9d hp>=.25": lambda r: r["hp_rank_2d"] < 0.40 and r["hp_rank_9d"] >= 0.25,
}
random.seed(1)
print(f"{'rule (per game)':28s}", *(f"{s:>22s}" for s in NG))
for lab, f in RULES.items():
    o = []
    for s in NG:
        c = collections.Counter(r["gid"] for r in R if r["src"] == s and ok(r) and f(r)); a = list(c.values()) + [0] * (NG[s] - len(c))
        b = sorted(sum(random.choices(a, k=len(a))) / len(a) for _ in range(500)); o.append(f"{sum(a)/len(a):5.2f} [{b[12]:.2f},{b[487]:.2f}] 0:{a.count(0)/len(a):3.0%}")
    print(f"{lab:28s}", *(f"{x:>22s}" for x in o))
S = {json.dumps([r["mv"], r["k"], r["tot"], r["n"]]) for r in R if r["src"] == "real" and ok(r) and RULES["A: 2d hp<.40"](r)}
print("real, rule A:"); 
for r in R:
    if r["src"] == "real" and ok(r) and RULES["A: 2d hp<.40"](r): print("  ", r["gid"], "ply", r["i"] + 1, r["mv"], f"stones {r['k']} freq {r['n']}/{r['tot']} loss {r['loss']} 9d {r['hp_rank_9d']:.2f} 2d {r['hp_rank_2d']:.2f} 3k {r['hp_rank_3k']:.2f} preaz {r['hp_preaz_9d']:.2f} E2d {r['E_rank_2d']}")
