"""計画の手順5: 色を伏せた確認用の一覧（HTML 1 枚）を作る。答えは別ファイル。usage: blind19.py
赤 15・緑 15（R1 の色・AI の手番の帯ごとに 3 局面ずつ、足りない帯の分は多い帯へ回す）。R1 で普通になる局面から、ユーザー案の条件を 3 組:
trap = 第一感 60% 未満で「間違えやすく損が大きい手」がある（R2 が足す分）8／many = 損の差が小さい有力手が 3 つ以上（trap 以外）7／
oldred = 今は赤だが第一感 60% 以上 6。合否は赤と緑だけで決め、3 組は規則に入れるかの参考にする。
同じ対局の 4 手番以内は選ばない。対局者名・日時は入れない"""
import json, random
from color19 import BANDS, D, load, rule
from corner import Board
R = "R1"; random.seed(20261225)
X = load(); G = {g["id"]: g for g in map(json.loads, open(D / "pos19.jsonl", encoding="utf-8"))}; used = []


def pick(pool, n):
    pool = pool[:]; random.shuffle(pool); got = []; per = [n // len(BANDS)] * len(BANDS)
    free = lambda x: all(u["gid"] != x["gid"] or abs(u["t"] - x["t"]) > 4 for u in used)
    for rnd in range(3 * n):
        for (a, b), k in zip(BANDS, per):
            if len(got) >= n: return got
            if sum(a <= y["t"] <= b for y in got) >= k + max(0, rnd - n): continue
            x = next((x for x in pool if a <= x["t"] <= b and x not in got and free(x)), None)
            if x: got.append(x); used.append(x)
    return got


S = [("red", x) for x in pick([x for x in X if rule(R, x) == "hard"], 15)] + [("green", x) for x in pick([x for x in X if rule(R, x) == "obv"], 15)]
N = [x for x in X if rule(R, x) == "norm"]; TR = lambda x: rule("R2", x) == "hard"
S += [("trap", x) for x in pick([x for x in N if TR(x)], 8)] + [("many", x) for x in pick([x for x in N if not TR(x) and x["good"] >= 3], 7)]
S += [("oldred", x) for x in pick([x for x in N if rule("R0", x) == "hard" and x["th"] >= 0.60], 6)]; random.shuffle(S)
items, key = [], []
for n, (lab, x) in enumerate(S, 1):
    g = G[x["gid"]]; b = Board(); [b.play(p, c) for c, p in g["init"]]; last = None
    for c, p in g["moves"][: x["i"]]:
        if p is not None: b.play(p, c)
        last = p
    items.append(dict(n=n, b="".join(".XO"[v + 1] for v in b.b), last=last, mv=g["moves"][x["i"]][1], c=x["ai"], ply=x["i"] + 1 + len(g["init"])))
    key.append(dict(n=n, label=lab, gid=x["gid"], t=x["t"], act=x["act"], top=x["top"], th=round(x["th"], 3), ha=round(x["ha"], 3), E=round(x["E"], 2), loss=x["loss"], good=x["good"], trap=round(x["trap"], 1), R0=rule("R0", x), R2=rule("R2", x), R1w=rule("R1w", x)))
(D / "blind19_key.json").write_text(json.dumps(key, indent=0), encoding="utf-8")
T = (__import__("pathlib").Path(__file__).with_name("blind19_template.html")).read_text(encoding="utf-8")
(D / "blind19.html").write_text(T.replace("/*DATA*/[]", json.dumps(items, separators=(",", ":"))), encoding="utf-8")
print("items", len(items), {l: sum(k["label"] == l for k in key) for l in ("red", "green", "trap", "many", "oldred")}, "bands", [[sum(a <= k["t"] <= b and k["label"] == l for k in key) for a, b in BANDS] for l in ("red", "green", "trap", "many", "oldred")], "games", len({k["gid"] for k in key}))
