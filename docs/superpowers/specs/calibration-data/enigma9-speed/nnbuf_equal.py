"""NN バッファ 19 と 9 で、同じ局面・同じ向き（nnRandomize=false）の NN 出力を比べる。"""
import sys, os, json, re
sys.path.insert(0, os.path.dirname(__file__))
from nnbuf_bench import Eng, MID
log = os.path.expanduser("~/.katrain/logs/game_20261223_040603.log")
pos = {}
for l in open(log, encoding="utf-8", errors="replace"):
    m = re.match(r"Sending query QUERY:\d+: (\{.*\})", l)
    if m:
        d = json.loads(m.group(1)); pos[json.dumps(d["moves"])] = d["moves"]
pos = list(pos.values())[::4][:150]
def run(extra):
    e = Eng("nnRandomize=false" + extra)
    a = e.wait([e.send(m, 1, own=True) for m in pos]); h = e.wait([e.send(m, 1, hp=True) for m in pos])
    s = e.wait([e.send(m, 500) for m in pos[:40]])
    e.close(); return a, h, s
B9 = ",maxBoardXSizeForNNBuffer=9,maxBoardYSizeForNNBuffer=9"
r = {k: run(x) for k, x in (("19", ""), ("19b", ""), ("9", B9))}
mx = lambda f, x, y: max(f(p, q) for p, q in zip(x, y))
va = lambda key: (lambda p, q: max(abs(u - v) for u, v in zip(p[key], q[key])))
for o in ("19b", "9"):
    a, b = r["19"], r[o]
    print(f"19 vs {o}: n={len(pos)} max|d policy|={mx(va('policy'), a[0], b[0]):.2e} max|d humanPolicy|={mx(va('humanPolicy'), a[1], b[1]):.2e} max|d ownership|={mx(va('ownership'), a[0], b[0]):.2e}",
          *(f"max|d {k}|={mx(lambda p, q: abs(p['rootInfo'][k] - q['rootInfo'][k]), a[0], b[0]):.2e}" for k in ("rawWinrate", "rawLead", "scoreLead")))
    d = [abs(p["rootInfo"]["scoreLead"] - q["rootInfo"]["scoreLead"]) for p, q in zip(a[2], b[2])]
    t = sum(p["moveInfos"][0]["move"] == q["moveInfos"][0]["move"] for p, q in zip(a[2], b[2]))
    print(f"   500 visits: mean|d lead|={sum(d)/len(d):.3f} max={max(d):.3f} same best {t}/{len(d)}")
