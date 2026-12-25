"""Y の手番の「素の難しさ」を KataGo で調べる（自分で起動した 1 個だけを使う）。途中から再開できる。
usage: probe_x.py <npz> <foxkifu dir> <秒の上限>  -> experiments/selfplay/ring3/y_probe.jsonl"""
import itertools, json, sys, time
import count_y as cy
from count_y import turns, isY, D, ROOT, stream, main_line
sys.path.insert(0, str(ROOT / "experiments/selfplay/e13q")); import lib13
lib13.N = 19
import subprocess, threading
COL = "ABCDEFGHJKLMNOPQRST"; gtp = lambda p: COL[p % 19] + str(19 - p // 19); PROF = ("rank_9d", "rank_2d", "preaz_9d", "rank_3k")


class KG19(lib13.KG):
    def __init__(s, threads=64):
        _P = subprocess.Popen
        def P(cmd, **k): return _P([c.replace("NNBuffer=13", "NNBuffer=19") for c in cmd], **k)
        lib13.subprocess.Popen = P
        try: super().__init__(threads=threads)
        finally: lib13.subprocess.Popen = _P

    def ask(s, init, moves, visits, profile=None):
        i = str(next(s.c)); s.ev[i] = threading.Event()
        q = dict(id=i, moves=[["BW"[c], gtp(p)] for c, p in moves], initialStones=[["BW"[c], gtp(p)] for c, p in init], rules="chinese", komi=7.0, boardXSize=19, boardYSize=19, maxVisits=visits, includePolicy=profile is not None)
        q["overrideSettings"] = dict(humanSLProfile=profile, ignorePreRootHistory=False) if profile else dict(wideRootNoise=0.04)
        with s.lock: s.p.stdin.write(json.dumps(q) + "\n"); s.p.stdin.flush()
        return i


if __name__ == "__main__":
    TL = float(sys.argv[3]); J = lambda f: [json.loads(l) for l in open(D / f, encoding="utf-8")]; W = []
    def add(src, gid, moves, init, who, loo=0):
        for x in turns(moves, init, who, loo):
            if isY(x): W.append((src, gid, x, init, moves[: x["i"]], who))
    for g in J("pos19.jsonl"): add("real", g["id"], g["moves"], g["init"], g["ai"])
    S = [g for g in J("self19.jsonl") if "handicap" not in g["src"] and "smoke" not in g["src"]]
    new = [g for g in S if "19-v3" in g["src"] or "user25" in g["src"]]; old = [g for g in S if g not in new][::4]
    for g in new: add("self-new", g["src"] + g["id"], g["moves"], [], g["ai"])
    n = 0
    for raw in itertools.islice(stream(sys.argv[2] + "/dl_9d/9d.7z"), 7, 60000, 600):
        r = main_line(raw)
        if r and r[0] >= 2016 and len(r[1]) >= 60: add("human", f"h{n}", [m for m in r[1] if m], [], n % 2, 1); n += 1
    for g in old: add("self-old", g["src"] + g["id"], g["moves"], [], g["ai"])
    out = D / "y_probe.jsonl"; done = {(a["gid"], a["i"]) for a in map(json.loads, open(out))} if out.exists() else set()
    W = [w for w in W if (w[1], w[2]["i"]) not in done]; print("todo", len(W), flush=True)
    e, t0, k = KG19(), time.time(), 0; f = open(out, "a", buffering=1)
    for a in range(0, len(W), 120):
        if time.time() - t0 > TL: break
        Q = [(w, e.ask(w[3], w[4], 500), [e.ask(w[3], w[4], 1, p) for p in PROF]) for w in W[a : a + 120]]
        for (src, gid, x, init, mv, who), i, hs in Q:
            r = e.get(i); sg = 1 if who == 0 else -1; H = {p: e.get(h)["humanPolicy"] for p, h in zip(PROF, hs)}
            val = {m["move"]: (round(sg * m["scoreLead"], 2), m["visits"]) for m in r["moveInfos"] if m["visits"] >= 2}
            ref = max(v for v, n_ in val.values() if n_ >= 10) if any(n_ >= 10 for _, n_ in val.values()) else max(v for v, _ in val.values())
            res = dict(src=src, gid=gid, i=x["i"], mv=gtp(x["p"]), k=x["k"], n=x["n"], tot=x["tot"], best=r["moveInfos"][0]["move"], loss=round(ref - val[gtp(x["p"])][0], 2) if gtp(x["p"]) in val else None)
            for p, h in H.items():
                res["hp_" + p] = round(max(0, h[x["p"]]), 4); C = sum(max(0, h[(19 - int(m[1:])) * 19 + COL.index(m[0])]) for m in val if m != "pass")
                res["E_" + p] = round(sum(max(0, h[(19 - int(m[1:])) * 19 + COL.index(m[0])]) * min(8, max(0, ref - v)) for m, (v, _) in val.items() if m != "pass") / C, 3) if C > 0 else None; res["top_" + p] = round(max(h[:361]), 4); res["cov_" + p] = round(C, 3)
            f.write(json.dumps(res) + "\n"); k += 1
        print(k, f"{time.time()-t0:.0f}s", flush=True)
    e.close(); print("done", k, "left", len(W) - k)
