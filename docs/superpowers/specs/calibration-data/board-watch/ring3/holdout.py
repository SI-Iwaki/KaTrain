"""計画の手順3: 下調べで見ていない側の対局で規則を比べる。usage: holdout.py 13|9 [規則 ...]
1 回目（R0 R1 R1c R1r）と、ユーザー案の条件を開発側で調べたあとに固定した R2・R1w の 2 回目だけ走らせた（2026-12-25）。
R2 = R1 ＋（p1 < 0.60 かつ 9段の確率 10% 以上で損 3 目以上の手がある）／R1w = R1 の p1 の上限を 0.60 にしたもの"""
import collections, contextlib, io, random, statistics as st, sys
from pathlib import Path
size = int(sys.argv[1]); src = Path(__file__).with_name("peek.py").read_text(encoding="utf-8")
assert src.count("if not dev(gi) or") == 1
with contextlib.redirect_stdout(io.StringIO()): exec(src.replace("if not dev(gi) or", "if dev(gi) or"))
def ecorr(x):
    hp, v = x["hp"], x["_v"]; C = sum(hp.get(m, 0) for m in v if m != "pass"); b = max(v.values()); U = max(0, 1 - hp.get("pass", 0) - C)
    return (sum(hp.get(m, 0) * min(8, max(0, b - s)) for m, s in v.items() if m != "pass") + U * 2.5) / max(1e-6, C + U)
V = {(str(r["id"][0]), r["id"][1]): r["val"] for r in rows}
for x in X: x["_v"] = V[(str(x["gi"]), x["p"])]
green = lambda x: x["act"] == x["top"] and x["th"] >= 0.8 and x["loss"] is not None and x["loss"] <= 2.0
def trap(x): b = max(x["_v"].values()); return any(x["hp"].get(m, 0) >= 0.10 and b - s >= 3 for m, s in x["_v"].items() if m != "pass")
def rule(name, x):
    if name == "R0": return kind(x) if not (kind(x) == "obv" and x["act"] != x["best"]) else "norm"
    if green(x): return "obv"
    if name == "R1w": return "hard" if x["th"] < 0.60 and x["E"] >= 0.3 else "norm"
    if name == "R2" and x["th"] < 0.60 and trap(x): return "hard"
    e = ecorr(x) if name == "R1c" else x["E"]
    return "hard" if (x["th"] < 0.45 and e >= 0.3) or (name == "R1r" and x["ha"] < 0.04) else "norm"
units = collections.defaultdict(list)
for x in Y: units[(str(x["gi"]), x["side"])].append(x)
ids = sorted(units); random.seed(3)
def stat(S, f):
    A = [x for x in S if f(x)]; n = len(A)
    return (n / len(S), sum(x["r"] >= 2 for x in A) / n, sum(x["r"] <= 1 for x in A) / n) if n else (0, float("nan"), float("nan"))
B = [[x for i in random.choices(ids, k=len(ids)) for x in units[i]] for _ in range(300)]; ci = lambda a: f"[{sorted(a)[7]:+.0%},{sorted(a)[292]:+.0%}]"
bl, bf = stat(Y, lambda x: True)[1:]; print(f"{size}x{size} holdout: turns {len(Y)} games {len({x['gi'] for x in Y})} | base long {bl:.0%} fast {bf:.0%}")
for r in sys.argv[2:] or ("R0", "R1", "R1c", "R1r"):
    for k in ("hard", "obv"):
        f = lambda x: rule(r, x) == k; s = stat(Y, f); d = [(stat(b, f)[1] - stat(b, lambda x: True)[1], stat(b, f)[2] - stat(b, lambda x: True)[2]) for b in B]
        print(f"  {r:4s}{k:5s} share {s[0]:4.0%} long {s[1]:4.0%} ({s[1]-bl:+.0%} {ci([a for a,_ in d])}) fast {s[2]:4.0%} ({s[2]-bf:+.0%} {ci([b for _,b in d])})")
