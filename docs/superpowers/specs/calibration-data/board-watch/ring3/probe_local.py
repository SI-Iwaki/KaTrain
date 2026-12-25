"""研究手の在庫（計画の手順4の条件と、隅の中だけの確率）。実戦と新しい自己対局は AI の 30 手番目まで全部、ほかは Y の手番だけ。
まず人間モデルだけで絞り、残った手だけ KataGo 500 visits で損を測る。usage: probe_local.py <npz> <foxkifu dir> -> ring3/local_probe.jsonl"""
import itertools, json, sys, time
from corner import CORNER, Board
from count_y import turns, isY, D, stream, main_line
from probe_x import KG19, PROF, gtp
J = lambda f: [json.loads(l) for l in open(D / f, encoding="utf-8")]; W = []


def add(src, gid, moves, init, who, loo=0, full=False):
    T = turns(moves, init, who, loo, upto=400 if full else 60)
    for x in T[:30] if full else T:
        if full or isY(x): W.append((src, gid, x, init, moves[: x["i"]], who))


for g in J("pos19.jsonl"): add("real", g["id"], g["moves"], g["init"], g["ai"], full=True)
S = [g for g in J("self19.jsonl") if "handicap" not in g["src"] and "smoke" not in g["src"]]
new = [g for g in S if "19-v3" in g["src"] or "user25" in g["src"]]; old = [g for g in S if g not in new][::4]
for g in new: add("self-new", g["src"] + g["id"], g["moves"], [], g["ai"], full=True)
for g in old: add("self-old", g["src"] + g["id"], g["moves"], [], g["ai"])
n = 0
for raw in itertools.islice(stream(sys.argv[2] + "/dl_9d/9d.7z"), 7, 60000, 600):
    r = main_line(raw)
    if r and r[0] >= 2016 and len(r[1]) >= 60: add("human", f"h{n}", [m for m in r[1] if m], [], n % 2, 1); n += 1
e, t0, R = KG19(threads=96), time.time(), []
for a in range(0, len(W), 200):
    Q = [(w, [e.ask(w[3], w[4], 1, p) for p in PROF]) for w in W[a : a + 200]]
    for (src, gid, x, init, mv, who), hs in Q:
        o = dict(src=src, gid=gid, i=x["i"], mv=gtp(x["p"]), k=x["k"], n=x["n"], tot=x["tot"], Y=isY(x)); c = CORNER[x["p"]]
        for p, i in zip(PROF, hs):
            h = e.get(i)["humanPolicy"]; s = sum(max(0, h[z]) for z in range(361) if c and CORNER[z] and CORNER[z][0] == c[0])
            o["hp_" + p] = round(max(0, h[x["p"]]), 4); o["loc_" + p] = round(max(0, h[x["p"]]) / s, 4) if s > 0.02 else None; o["cor_" + p] = round(s, 3)
        R.append((o, init, mv, who, x["p"]))
print("policies", len(R), f"{time.time()-t0:.0f}s", flush=True)
g9 = lambda o, k, b: o[k + "rank_9d"] is not None and any(o[k + p] is not None and o[k + "rank_9d"] - o[k + p] >= b for p in PROF[1:])
P = [z for z in R if g9(z[0], "hp_", 0.2) or g9(z[0], "loc_", 0.2)]
for a in range(0, len(P), 150):
    for (o, init, mv, who, p), i in [(z, e.ask(z[1], z[2], 500)) for z in P[a : a + 150]]:
        r = e.get(i); sg = 1 if who == 0 else -1; v = {m["move"]: (sg * m["scoreLead"], m["visits"]) for m in r["moveInfos"] if m["visits"] >= 2}
        ref = max([s for s, k in v.values() if k >= 10] or [s for s, _ in v.values()]); o["loss"] = round(max(0, ref - v[gtp(p)][0]), 2) if gtp(p) in v else None
e.close(); open(D / "local_probe.jsonl", "w").write("".join(json.dumps(z[0]) + "\n" for z in R)); print("searched", len(P), f"{time.time()-t0:.0f}s")
