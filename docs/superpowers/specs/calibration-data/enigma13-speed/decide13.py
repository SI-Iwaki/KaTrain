"""難解＋13路: 同じ局面を NN バッファ 19 と 13 で別々に解析して決めた手を比べる（KataGo を使う）。

使い方: python decide13.py <19|13> <出力.json> <間隔> <sgf> ...   各局面 2 回（同じ大きさどうしの揺れを見るため・毎回キャッシュを空にする）
        python decide13.py report <19 の json> <13 の json>
"""
import atexit, json, os, random, statistics as st, sys, time
if sys.argv[1] == "report":
    a, b = (json.load(open(p)) for p in sys.argv[2:4]); keys = sorted(set(map(tuple, (r["k"] for r in a))) & set(map(tuple, (r["k"] for r in b))))
    A, B = ({tuple(r["k"]): r["runs"] for r in x} for x in (a, b)); n = len(keys)
    same = lambda x, y: sum(p["move"] == q["move"] for p, q in ((x(k), y(k)) for k in keys))
    print("positions", n, "| same move: 19 vs 19", same(lambda k: A[k][0], lambda k: A[k][1]), "13 vs 13", same(lambda k: B[k][0], lambda k: B[k][1]),
          "19 vs 13", [same(lambda k, i=i: A[k][i], lambda k, j=j: B[k][j]) for i in (0, 1) for j in (0, 1)])
    for name, X in (("19", A), ("13", B)):
        rs = [r for k in keys for r in X[k]]; g = lambda f: st.mean(r[f] for r in rs if r[f] is not None)
        print(f"buffer {name}: not best {sum(r['move'] != r['best'] for r in rs)}/{len(rs)}  dE {g('e'):.3f}  trap {g('find'):.3f}  loss {g('loss'):.3f}  root lead {g('lead'):+.3f}")
    for f, name in (("e", "dE"), ("find", "trap"), ("loss", "loss")):
        d = [st.mean(r[f] for r in B[k]) - st.mean(r[f] for r in A[k]) for k in keys if all(r[f] is not None for r in A[k] + B[k])]
        print(f"13 - 19 {name}: {st.mean(d):+.3f} +- {1.96 * st.stdev(d) / len(d) ** .5:.3f} (n={len(d)})")
    sys.exit()
os.environ["KIVY_NO_ARGS"] = "1"; sys.path.insert(0, os.getcwd())
import katrain.core.ai as A
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN
from katrain.core.engine import KataGoEngine
from katrain.core.game import BaseGame, Game, GameNode
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import load_sgf_to_move
side, out, step, files = int(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4:]
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=1, quiet=True)
E = KataGoEngine(stub, stub.config("engine")); atexit.register(E.shutdown, finish=False)
def wait(fn, lim=60):
    t = time.time()
    while not fn(): time.sleep(0.002); E.check_alive(exception_if_dead=True); assert time.time() - t < lim
if side == 13: E.prefer_board_len(13); wait(lambda: E.nn_board_len == 13)
assert E.nn_board_len == side
rows, settings = [], stub.config("ai/ai:enigma13plus")
for path in files:
    node = load_sgf_to_move(path, 0); km, moves = node.root.komi, []
    while node.children: node = node.children[0]; moves.append(node.move)
    for d in range(4, min(len(moves), 110), step):
        runs = []
        for i in range(2):
            wait(E.is_idle); E.send_query({"action": "clear_cache"}, None, None); time.sleep(0.05)
            g = Game.__new__(Game); BaseGame.__init__(g, stub, move_tree=GameNode(properties={"SZ": 13, "RU": "chinese", "KM": km}))
            g.engines = {"B": E, "W": E}; g.region_of_interest = None; stub.game = g
            for mv in moves[:d]: BaseGame.play(g, mv, ignore_ko=True)
            cn = g.current_node; cn.analyze(E); wait(lambda: cn.analysis_complete)
            random.seed(1); s = A.Enigma13PlusStrategy(g, dict(settings)); mv, _ = s.generate_move(); rd = s.ring_decision or {}
            c = {m["move"]: m for m in cn.candidate_moves}; e = rd.get("delta_e") or 0.0; f = float(bool(rd.get("trap")))  # 最善手より相手が間違えやすい目数・罠の印
            runs.append(dict(move=mv.gtp(), best=cn.candidate_moves[0]["move"], e=e, find=f, loss=max(0.0, c[mv.gtp()]["relativePointsLost"]) if mv.gtp() in c else None, lead=cn.analysis["root"]["scoreLead"], visits=cn.analysis["root"]["visits"], rd={k: v for k, v in rd.items() if isinstance(v, (int, float, str, bool, type(None)))}))
        rows.append(dict(k=[os.path.basename(path), d], runs=runs)); json.dump(rows, open(out, "w"))
print("done", len(rows)); E.shutdown(finish=False)
