"""「よく出る隅の局面で、よく打たれる手を選んだ」手番（Y）を数える。usage: count_y.py <npz> <foxkifu dir>
Y: 隅の石 >= 2（打つ前）・局面が 20 局以上・その手が 10 局以上かつ 10% 以上。人の対局は自分の 1 局を引いて数える"""
import collections, itertools, json, sys
from pathlib import Path
import numpy as np
from corner import Board
from build_corner_table import stream, main_line
ROOT = Path(__file__).resolve().parents[6]; D = ROOT / "experiments/selfplay/ring3"
t = np.load(sys.argv[1]); T = {}; TOT = {}
for s, m, n, tot in zip(t["s"].tolist(), t["m"].tolist(), t["n"].tolist(), t["tot"].tolist()): T[(s, m)] = n; TOT[s] = tot


def turns(moves, init, who, loo=0, upto=60):
    b = Board()
    for c, p in init: b.play(p, c)
    out = []
    for i, (c, p) in enumerate(moves):
        if p is None: continue
        if c == who and i + len(init) < upto:
            v = b.look(p, c)
            tot = TOT.get(v[0], 0) - loo if v else 0; n = T.get((v[0], v[1]), 0) - loo if v else 0
            out.append(dict(i=i, p=p, k=v[2] if v else None, tot=max(0, tot), n=max(0, n)))
        if not b.play(p, c): break
    return out


isY = lambda x, kmin=2: x["k"] is not None and x["k"] >= kmin and x["tot"] >= 20 and x["n"] >= 10 and x["n"] >= 0.1 * x["tot"]


def report(lab, G):
    X = [x for g in G for x in g]; n = max(1, len(G)); Y = [x for x in X if isY(x)]
    band = lambda a, b: sum(a <= x["i"] < b for x in Y) / n
    print(f"{lab:34s} games {len(G):4d} | Y/game {len(Y)/n:5.2f} (k>=3 {sum(isY(x,3) for x in X)/n:4.2f}, k>=5 {sum(isY(x,5) for x in X)/n:4.2f}) | ply 0-9 {band(0,10):.2f} 10-19 {band(10,20):.2f} 20-39 {band(20,40):.2f} 40-59 {band(40,60):.2f} | games with 0: {sum(not any(map(isY,g)) for g in G)/n:.0%} | known state, other move /game {sum(x['k'] is not None and x['k']>=2 and x['tot']>=20 and not isY(x) for x in X)/n:.2f}")


if __name__ == "__main__":
    J = lambda f: [json.loads(l) for l in open(D / f, encoding="utf-8")]
    real, self_ = J("pos19.jsonl"), [g for g in J("self19.jsonl") if "handicap" not in g["src"] and "smoke" not in g["src"]]
    report("real enigma19plus", [turns(g["moves"], g["init"], g["ai"]) for g in real]); report("  opponents in the same games", [turns(g["moves"], g["init"], 1 - g["ai"]) for g in real])
    by = collections.defaultdict(list)
    for g in self_: by["selfplay 19-v3 (latest)" if "19-v3" in g["src"] else "selfplay user25" if "user25" in g["src"] else "selfplay older"].append(turns(g["moves"], [], g["ai"]))
    for k in by: report(k, by[k])
    H = []
    for raw in itertools.islice(stream(sys.argv[2] + "/dl_9d/9d.7z"), 0, 60000, 15):
        r = main_line(raw)
        if r and r[0] >= 2016 and len(r[1]) >= 60: H.append(turns([m for m in r[1] if m], [], len(H) % 2, loo=1))
    report("human 9d (leave one out)", H)
