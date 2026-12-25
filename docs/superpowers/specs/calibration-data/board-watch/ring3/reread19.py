"""計画の手順4: 19路の実戦の AI の手番を本番と同じ条件（2500 visits・wideRootNoise 0.04・9段 8 visits・実際のルールとコミ）で読み直す。
1 局面ごとに追記し、途中から再開できる。usage: reread19.py  -> experiments/selfplay/ring3/reread19.jsonl"""
import collections, json, os, re, sys, time
from corner import Board
from count_y import D
from probe_x import KG19, gtp
from ai_games_lib import rules_of
G = [json.loads(l) for l in open(D / "pos19.jsonl", encoding="utf-8")]; out = D / "reread19.jsonl"
done = {(r["gid"], r["i"]) for r in map(json.loads, open(out))} if out.exists() else set(); W = []; skip = 0
for g in G:
    ru, komi = rules_of(g["id"]); ai = [(i, p) for i, (c, p) in enumerate(g["moves"]) if c == g["ai"] and p is not None]; j = 0
    for t, ring in enumerate(g["ring"]):
        k = next((k for k in range(j, min(len(ai), j + 4)) if gtp(ai[k][1]) == ring[0]), None)
        if k is None: skip += 1; continue
        j = k + 1; W.append((g, t, ai[k][0], ring, ru, komi))
print("turns", len(W), "unmatched", skip, collections.Counter((w[4], w[5]) for w in W), flush=True); W = [w for w in W if (w[0]["id"], w[2]) not in done]
import threading


def ask(e, g, i, ru, komi, visits, human):
    q_id = str(next(e.c)); e.ev[q_id] = threading.Event()
    q = dict(id=q_id, moves=[["BW"[c], gtp(p) if p is not None else "pass"] for c, p in g["moves"][:i]], initialStones=[["BW"[c], gtp(p)] for c, p in g["init"]], rules=ru, komi=komi, boardXSize=19, boardYSize=19, maxVisits=visits, includePolicy=True)
    if i == 0: q["initialPlayer"] = "BW"[g["ai"]]
    q["overrideSettings"] = dict(humanSLProfile="rank_9d", ignorePreRootHistory=False) if human else dict(wideRootNoise=0.04)
    with e.lock: e.p.stdin.write(json.dumps(q) + "\n"); e.p.stdin.flush()
    return q_id


if W:
    e, t0, f = KG19(threads=24), time.time(), open(out, "a", buffering=1)
    for a in range(0, len(W), 48):
        for (g, t, i, ring, ru, komi), h, q in [(w, ask(e, w[0], w[2], w[4], w[5], 8, True), ask(e, w[0], w[2], w[4], w[5], 2500, False)) for w in W[a : a + 48]]:
            H, r = e.get(h)["humanPolicy"], e.get(q)
            f.write(json.dumps(dict(gid=g["id"], t=t, i=i, ai=g["ai"], ring=ring, hp=[round(x, 5) for x in H], pol=[round(x, 5) for x in r["policy"]], stdev=r["rootInfo"].get("scoreStdev"), lead=r["rootInfo"]["scoreLead"],
                mi=[{k: m[k] for k in ("move", "order", "visits", "scoreLead", "prior")} for m in r["moveInfos"]])) + "\n")
        print(a + 48, f"{time.time()-t0:.0f}s", flush=True)
    e.close()
print("done")
