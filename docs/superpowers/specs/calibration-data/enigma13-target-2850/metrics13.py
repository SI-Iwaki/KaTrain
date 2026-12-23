"""自己対局の判定表: 勝率・一致率・正確度・罠の鋭さ（KataGo 不要）。usage (repo root): python experiments/selfplay/e13q/metrics13.py <run-dir>... [--cmp A B]
同じアーム名は複数の run をまとめる。鋭い罠 = E>=1 かつ相手の正解発見率 <=25%（全 AI 手番に対する割合）。相手の損は AI のリードが +-15 目以内の手番だけ。"""
import collections, glob, json, math, os, re, statistics as st, sys

os.environ["KIVY_NO_ARGS"] = "1"
sys.path.insert(0, os.getcwd())
F = {k: re.compile(rf"\b{k}=(-?[0-9.]+)") for k in ("find_hp", "own_hp", "E", "vloss")}


def acc_one(a):
    from katrain.core.game import KaTrainSGF

    s, c = a
    node, R = KaTrainSGF.parse_file(s), []
    while True:
        if node.analysis_from_sgf:
            node.load_analysis()
        if node.parent and node.player == c and node.points_lost is not None and not node.is_pass:
            pl, cm = max(0, node.points_lost), [x for x in node.parent.candidate_moves if x.get("order", 99) < 1000 and "prior" in x]
            ps = sum(x["prior"] for x in cm)
            w = min(1.0, sum(max(x["pointsLost"], 0) * x["prior"] for x in cm) / (ps or 1e-6))
            R.append((pl, max(0.05, min(1.0, max(w, pl / 4)))))
        if not node.children:
            break
        node = node.children[0]
    return 100 * 0.75 ** (sum(p * w for p, w in R) / max(1e-9, sum(w for _, w in R)))


def main():
    from multiprocessing import Pool

    av = sys.argv[1:]
    cmp_ = av[av.index("--cmp") + 1 :][:2] if "--cmp" in av else None
    dirs = av[: av.index("--cmp")] if cmp_ else av
    G, jobs = {}, []
    for d in dirs:
        for l in open(d + "/games.jsonl", encoding="utf-8"):
            g = json.loads(l)
            if g.get("result") not in ("win", "loss", "jigo"):
                continue
            k = (g["arm"], g["seed"])
            s = glob.glob(f"{d}/sgf/{k[0]}_{k[1]}_*.sgf")
            G[k] = dict(g=g, m=[], t=[])
            if s:
                jobs.append((k, (s[0], g["ai_color"])))
        for l in open(d + "/moves.jsonl", encoding="utf-8"):
            r = json.loads(l)
            if (r["arm"], r["seed"]) in G and not r.get("trailing_pass"):
                G[(r["arm"], r["seed"])]["m"].append(r)
        for f in glob.glob(d + "/logs/*.log"):
            a, seed, _ = os.path.basename(f).rsplit("_", 2)
            if (a, int(seed)) in G:
                for l in open(f, encoding="utf-8", errors="replace"):
                    if ": played " in l and "E=" in l:
                        head = l.split(" instead of ")[0]
                        x = {n: float(m.group(1)) for n, q in F.items() if (m := q.search(head))}
                        x["route"] = l.split("] ", 1)[-1].split(":")[0]
                        G[(a, int(seed))]["t"].append(x)
    with Pool(6) as p:
        for (k, _), v in zip(jobs, p.map(acc_one, [j for _, j in jobs])):
            G[k]["acc"] = v
    T = collections.defaultdict(dict)
    for (a, s), x in G.items():
        me, op = [r for r in x["m"] if r["is_ai"]], [r for r in x["m"] if not r["is_ai"]]
        near = [r["loss"] or 0 for r in op if abs(r["lead_before_ai"] or 0) <= 15]
        sharp = [t for t in x["t"] if t.get("E", 0) >= 1 and t.get("find_hp", 1) <= 0.25]
        me80, op80 = [r for r in me if r["depth"] <= 80], [r["loss"] or 0 for r in op if r["depth"] <= 80 and abs(r["lead_before_ai"] or 0) <= 15]
        T[a][s] = dict(win={"win": 1, "loss": 0, "jigo": 0.5}[x["g"]["result"]], match=100 * x["g"]["own_top1"], acc=x.get("acc", float("nan")), own=st.mean(r["loss"] or 0 for r in me),
                       opp=st.mean(near or [0]), mist=sum(v >= 2 for v in near), sharp=100 * len(sharp) / len(me), E=st.mean([t["E"] for t in x["t"] if "E" in t] or [0]),
                       find=100 * st.mean([t["find_hp"] for t in x["t"] if "find_hp" in t] or [0]), hp5=100 * sum(t.get("own_hp", 1) < 0.01 for t in x["t"]) / len(me), minlead=min(r["lead_before_ai"] or 0 for r in me), oppm=100 * (x["g"].get("opp_top1") or 0),
                       m80=100 * st.mean(bool(r["match"]) for r in me80), own80=st.mean(r["loss"] or 0 for r in me80), opp80=st.mean(op80 or [0]), len=max(r["depth"] for r in x["m"]))
    ks = ("win", "match", "acc", "own", "opp", "mist", "sharp", "E", "find", "hp5", "minlead", "oppm", "m80", "own80", "opp80", "len")
    print("arm          n   " + " ".join(f"{k:>12s}" for k in ks) + "   (mean+-se)")
    for a in T:
        v = list(T[a].values())
        print(f"{a:10s} {len(v):3d}   " + " ".join(f"{st.mean(x[k] for x in v):6.2f}+-{st.stdev([x[k] for x in v])/math.sqrt(len(v)) if len(v)>1 else 0:4.2f}" for k in ks))
    if cmp_:
        A, B = (T[c] for c in cmp_)
        c = sorted(set(A) & set(B))
        print(f"{cmp_[0]} - {cmp_[1]} paired n={len(c)}: " + " ".join(f"{k} {st.mean(z):+.2f}+-{st.stdev(z)/math.sqrt(len(z)):.2f}" for k in ks if (z := [A[s][k] - B[s][k] for s in c])))


if __name__ == "__main__":
    main()
