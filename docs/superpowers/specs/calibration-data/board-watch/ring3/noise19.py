"""9段の確率の揺れを測る: 読み直しと同じ 8 visits の問い合わせを、別プロセスで 2 回繰り返す（nnRandomize で盤の向きが毎回変わる）。
usage: noise19.py <npz>  -> experiments/selfplay/ring3/noise19.jsonl（gid, i, 2 回分の hp）"""
import json, sys, time
from ai_games_lib import rules_of
from count_y import D
from probe_x import KG19
G = {g["id"]: g for g in map(json.loads, open(D / "pos19.jsonl", encoding="utf-8"))}; K = [(r["gid"], r["i"]) for r in map(json.loads, open(D / "reread19.jsonl"))]
RU = {g: rules_of(g) for g in G}; sys.argv = sys.argv[:2]
import importlib.util, pathlib
src = pathlib.Path(__file__).with_name("reread19.py").read_text(encoding="utf-8"); ns = {}
exec("import json, threading\nfrom probe_x import gtp\n" + src[src.index("def ask(") : src.index("if W:")], ns); out = []
for rep in range(2):
    e, t0 = KG19(threads=64), time.time(); q = [ns["ask"](e, G[g], i, *RU[g], 8, True) for g, i in K]
    out.append([[round(x, 5) for x in e.get(z)["humanPolicy"]] for z in q]); e.close(); print("run", rep, len(q), f"{time.time()-t0:.0f}s", flush=True)
open(D / "noise19.jsonl", "w").write("".join(json.dumps(dict(gid=g, i=i, hp=[a, b])) + "\n" for (g, i), a, b in zip(K, *out)))
