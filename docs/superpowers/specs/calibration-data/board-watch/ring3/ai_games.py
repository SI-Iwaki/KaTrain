"""難解＋19路の棋譜を {src, id, ai(0/1), moves:[[色,点]..], init, ring} の1行ずつにする（対局者名なし）。
実戦 = ~/.katrain/logs（40本で消えるので experiments/selfplay/ring3/pos19.jsonl に退避する）、自己対局 = moves.jsonl"""
import collections, glob, json, os, re, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
ROOT = Path(__file__).resolve().parents[6]; OUT = ROOT / "experiments/selfplay/ring3"; OUT.mkdir(parents=True, exist_ok=True)
COL = "ABCDEFGHJKLMNOPQRST"
pt = lambda g: None if g.lower() == "pass" else (19 - int(g[1:])) * 19 + COL.index(g[0].upper())


def real(f):
    best, ring, strat = None, [], collections.Counter()
    for l in open(f, encoding="utf-8", errors="replace"):
        if l.startswith("Sending query") and '"boardXSize": 19' in l:
            m = re.match(r"Sending query \S+: (\{.*\})\s*$", l)
            q = json.loads(m[1]) if m else None
            if q and 1000 <= q.get("priority", 0) < 2000 and "moves" in q and (best is None or len(q["moves"]) >= len(best["moves"])): best = q
        elif l.startswith("盤面監視") and "の難易度" in l:
            m = re.match(r"盤面監視: (\S+) の難易度 (\S+?)（(?:9段の期待損失 ([\d.]+)目・)?第一感 (\S+) (\d+)%", l)
            if m: ring.append([m[1], {"普通": "norm", "明らか": "obv", "難解": "hard", "速着手": "obv", "長考手": "hard"}[m[2]], float(m[3]) if m[3] else None, m[4], int(m[5]) / 100])
        elif "Strategy] 着手決定" in l: strat[l[1 : l.index("]")]] += 1
    if best is None or not ring: return None
    mv = [["BW".index(c), pt(g)] for c, g in best["moves"]]; init = [["BW".index(c), pt(g)] for c, g in best.get("initialStones", [])]
    rp = [pt(r[0]) for r in ring]
    hit = [sum(1 for c, p in mv if c == a and p in set(rp)) for a in (0, 1)]; ai = int(hit[1] > hit[0])
    return dict(src="real", id=os.path.basename(f)[5:20], ai=ai, moves=mv, init=init, ring=ring, strat=strat.most_common(1)[0][0] if strat else None, ring_found=sum(p in {q for c, q in mv if c == ai} for p in rp))


fs = sorted(glob.glob(os.path.expanduser("~/.katrain/logs/game_*.log")))
with ThreadPoolExecutor(8) as ex: R = [r for r in ex.map(real, fs) if r]
if R: open(OUT / "pos19.jsonl", "w", encoding="utf-8").write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in R))
print("real games", len(R), "AI turns", sum(len(r["ring"]) for r in R), "found in main line", sum(r["ring_found"] for r in R), "with init stones", sum(bool(r["init"]) for r in R), collections.Counter(r["strat"] for r in R))
S = []
for run in sorted(glob.glob(str(ROOT / "experiments/selfplay/2026*/run.json"))):
    d = os.path.dirname(run)
    if "enigma19plus" not in open(run, encoding="utf-8").read(): continue
    G = collections.defaultdict(dict)
    for l in open(d + "/moves.jsonl", encoding="utf-8"):
        r = json.loads(l); G[(r["arm"], r["seed"])][r["depth"]] = r
    for (arm, seed), g in G.items():
        ds = sorted(g)
        if ds != list(range(1, len(ds) + 1)): continue
        S.append(dict(src=os.path.basename(d), id=f"{arm}-{seed}", ai=next("BW".index(r["player"]) for r in g.values() if r["is_ai"]), moves=[["BW".index(g[k]["player"]), pt(g[k]["move"])] for k in ds], init=[]))
open(OUT / "self19.jsonl", "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in S))
print("selfplay games", len(S), collections.Counter(r["src"] for r in S))
