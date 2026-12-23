"""人の 1 手の損を、素のモデルと「3 目超の悪手を除外」の混ぜ具合 p で表し、レートとの関係から 2850 の位置を出す（人ごとに再標本）。"""
import collections, json, random, sys
import numpy as np
from lib13 import *

GS = {g["gid"]: g for g in games()}
num = {}
for g in GS.values():
    for u in g["ids"]:
        num.setdefault(u, len(num))
X = []
for l in open(D / "fit.jsonl"):
    r = json.loads(l)
    gi, p = r["id"]
    v = {**r["ext"], **r["val"]}
    if r["act"] not in v:
        continue
    b = r["val"].get(r["best"], r["lead"])

    def model(prof, ml):
        src = v if ml is None else r["val"]
        pol = {m: q for m, q in r["H"][prof] if m in src and (ml is None or b - src[m] <= ml)} or {r["best"]: 1}
        z = sum(pol.values())
        return [sum(q * min(20, max(0, b - v.get(m, b))) for m, q in pol.items()) / z, pol.get(r["best"], 0) / z, sum(q for m, q in pol.items() if b - v.get(m, b) >= 3) / z]

    h = min(20, max(0, b - v[r["act"]]))
    X.append(dict(u=num[GS[gi]["ids"][p % 2]], R=r["R"], p=p, close=abs(r["lead"]) <= 6, h=[h, float(r["act"] == r["best"]), float(h >= 3)],
                  raw=model("proyear_2023", None), f3=model("proyear_2023", 3.0), r9=model("rank_9d", None), f2=model("proyear_2023", 2.0), f1=model("proyear_2023", 1.0)))
# 機械らしい口座を除く（人ごと・6 目差以内の損 < 0.2 かつ一致率 >= 62%・20 局面以上。レート帯によらず同じ基準）
if "--humans" in sys.argv:
    _b = collections.defaultdict(list)
    for x in X:
        if x["close"]:
            _b[x["u"]].append(x)
    _m = {u: (sum(y["h"][0] for y in v) / len(v), sum(y["h"][1] for y in v) / len(v), len(v), sum(y["R"] for y in v) / len(v)) for u, v in _b.items()}
    drop = {u for u, (l, t, n, _) in _m.items() if n >= 20 and l < 0.2 and t >= 0.62}
    print("dropped engine-like accounts:", [(f"meanR {_m[u][3]:.0f}", f"loss {_m[u][0]:.2f}", f"top1 {_m[u][1]:.0%}", _m[u][2]) for u in drop])
    X = [x for x in X if x["u"] not in drop]
A = lambda Y, k: np.array([y[k] for y in Y])
T, W, R0 = 2850, 300, None


def line(lab, Y):
    if len(Y) < 30:
        return
    s = " ".join(f"{k}:{A(Y,k).mean(0)[0]:.2f}/{100*A(Y,k).mean(0)[1]:.0f}%/{100*A(Y,k).mean(0)[2]:.1f}%" for k in ("h", "raw", "r9", "f3", "f2", "f1"))
    a, b, h = A(Y, "raw").mean(0)[0], A(Y, "f3").mean(0)[0], A(Y, "h").mean(0)[0]
    print(f"{lab:24s} n={len(Y):5d} people={len({y['u'] for y in Y}):2d} meanR={np.mean([y['R'] for y in Y]):.0f} | {s} | p={(a-h)/(a-b):.2f}")


def p_at(Y, T):
    """h = raw - (raw-f3)*(c0+c1*(R-T)/100) の最小二乗。c0 が T の位置の p"""
    d = A(Y, "raw")[:, 0] - A(Y, "f3")[:, 0]
    y = A(Y, "raw")[:, 0] - A(Y, "h")[:, 0]
    z = (np.array([q["R"] for q in Y]) - T) / 100
    M = np.array([[d.sum(), (d * z).sum()], [(d * z).sum(), (d * z * z).sum()]])
    return np.linalg.solve(M, [y.sum(), (y * z).sum()])


print("columns: loss per move / top1 / 3+ point blunders;  h=human raw=proyear r9=rank_9d f3,f2,f1=filter every move")
for lab, c in (("all", lambda y: 1), ("close(|lead|<=6)", lambda y: y["close"])):
    Y = [y for y in X if c(y)]
    print("==", lab)
    line("all", Y)
    for lo, hi in ((2500, 2600), (2600, 2700), (2700, 2775), (2775, 3000)):
        line(f"R {lo}-{hi}", [y for y in Y if lo <= y["R"] < hi])
    for lo, hi in ((0, 20), (20, 50), (50, 80), (80, 300)):
        line(f"moves {lo}-{hi}", [y for y in Y if lo <= y["p"] < hi])
    by = collections.defaultdict(list)
    for y in Y:
        by[y["u"]].append(y)
    ids, rnd = list(by), random.Random(3)
    B = np.array([p_at([y for i in rnd.choices(ids, k=len(ids)) for y in by[i]], T) for _ in range(W)])
    c0, c1 = p_at(Y, T)
    q = np.percentile(B, [2.5, 97.5], axis=0)
    print(f"-> p at {T}: {c0:.2f} (95% {q[0,0]:.2f}..{q[1,0]:.2f}), slope per 100 rating {c1:+.2f} (95% {q[0,1]:+.2f}..{q[1,1]:+.2f})")

    for lo in (2500, 2700):
        for a, c in ((75, 100), (100, 300)):
            Z = [y for y in Y if y["R"] >= lo and a <= y["p"] < c]
            if Z:
                line(f"yose R>={lo} {a}-{c}", Z)
