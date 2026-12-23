"""2500 以上の人が実際に打った局面で、人の損と相手モデルの期待損失を比べる。
collect: fit13.py collect <n> <time-limit>   → quest/fit.jsonl（局面ごとに各手の損と 2 モデルの方策）"""
import collections, json, random, sys, time
from lib13 import *

OUT, PROF = D / "fit.jsonl", ("proyear_2023", "rank_9d")


def vec(d):
    return [["pass" if i == N * N else COLS[i % N] + str(N - i // N), round(p, 4)] for i, p in enumerate(d["humanPolicy"]) if p and p >= 0.004]


def collect(n, TL):
    done = {tuple(json.loads(l)["id"]) for l in open(OUT)} if OUT.exists() else set()
    GS = {g["gid"]: g for g in games()}
    P = [(i, p) for i, g in GS.items() if "opp:bot" not in g["attrs"] for p in range(4, len(g["moves"])) if None not in g["moves"][: p + 1] and g["R"][p % 2] >= 2500]
    random.Random(5).shuffle(P)
    P = sorted((x for x in P if x not in done), key=lambda x: GS[x[0]]["R"][x[1] % 2] < 2700)[:n]
    e, t0, q, q2, k = KG(threads=128), time.time(), collections.deque(), collections.deque(), 0
    out = open(OUT, "a", buffering=1)

    def drain():
        nonlocal k
        gi, p, a, hs = q.popleft()
        g, r, sg = GS[gi], e.get(a), 1 if p % 2 == 0 else -1
        H = [vec(e.get(h)) for h in hs]
        val = {m["move"]: round(m["scoreLead"] * sg, 2) for m in r["moveInfos"] if m["visits"] >= 8}
        act = gtp(g["moves"][p])
        need = [m for m in {act} | {m for h in H for m, pr in h if pr >= 0.03} if m not in val and m != "pass"]
        q2.append((gi, p, r["rootInfo"]["scoreLead"] * sg, r["moveInfos"][0]["move"], val, H, act, [(m, e.send(mvs(g["moves"][:p]) + [["BW"[p % 2], m]], 100)) for m in need]))
        k += 1

    def drain2():
        gi, p, ld, best, val, H, act, ch = q2.popleft()
        sg, ex = 1 if p % 2 == 0 else -1, {}
        for m, i in ch:
            try:
                ex[m] = round(e.get(i)["rootInfo"]["scoreLead"] * sg, 2)
            except RuntimeError:
                pass
        out.write(json.dumps(dict(id=[gi, p], R=GS[gi]["R"][p % 2], lead=round(ld, 2), best=best, val=val, ext=ex, H=dict(zip(PROF, H)), act=act)) + "\n")

    for gi, p in P:
        if time.time() - t0 > TL:
            break
        s = mvs(GS[gi]["moves"][:p])
        q.append((gi, p, e.send(s, 500, wideRootNoise=0.04), [e.send(s, 1, profile=x) for x in PROF]))
        if len(q) >= 140:
            drain()
        if len(q2) >= 70:
            drain2()
    while q:
        drain()
    while q2:
        drain2()
    out.close()
    e.close()
    print(f"collected {k} of {len(P)} in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    collect(int(sys.argv[2]), float(sys.argv[3]))
