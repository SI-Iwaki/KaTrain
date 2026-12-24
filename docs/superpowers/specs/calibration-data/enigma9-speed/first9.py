"""9路の空の盤の黒番の初手: 先に何も読まない（cold）・局面だけ読む（rootwarm）・初手の決定まで済ませておく（full）の時間と手。

使い方: python first9.py <katrain のルート> <出力.json> <回数>
"""
import atexit, collections, json, os, sys, time
os.environ["KIVY_NO_ARGS"] = "1"
root, out, reps = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, root)
import katrain.core.ai as A
from katrain.core.board_watch import apply_game_watch_flags, board_sgf
from katrain.core.engine import KataGoEngine
from katrain.core.game import Game, KaTrainSGF
from katrain_debug.katrain_stub import KaTrainStub
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=1, quiet=True)
E = KataGoEngine(stub, stub.config("engine")); atexit.register(E.shutdown, finish=False)
def wait(fn, lim=60):
    t = time.time()
    while not fn():
        time.sleep(0.001); E.check_alive(exception_if_dead=True); assert time.time() - t < lim
settings = stub.config("ai/ai:enigma9plus")
def start_game():
    g = Game(stub, E, move_tree=KaTrainSGF.parse_sgf(board_sgf([[None] * 9 for _ in range(9)], 7.0, "chinese", "B")))
    apply_game_watch_flags(g, stub.config("board_watch")); return g
MIRROR = ("C5", "G5", "E3", "E7")
def first():
    t0 = time.time(); g = start_game(); wait(lambda: g.current_node.analysis_complete); t1 = time.time(); n = len(stub.logs)
    s = A.Enigma9PlusStrategy(g, settings); move, _ = s.generate_move(); t2 = time.time(); wait(E.is_idle)
    cm = {c["move"]: (c["order"], c["visits"], round(c["pointsLost"], 3)) for c in g.current_node.candidate_moves if c["move"] in MIRROR}
    sc = [str(m).split("Score ")[1][:175] for m, _ in stub.logs[n:] if "Score " in str(m) and str(m).split("Score ")[1][:2] in MIRROR]
    return dict(root=t1 - t0, gen=t2 - t1, move=move.gtp(), cands=cm, scores=sc)
E.prefer_board_len(9); wait(lambda: E.nn_board_len == 9); first()
res = {"cold": [], "rootwarm": [], "full": []}
for k in range(reps):
    for arm in res:
        E.on_new_game(); E.send_query({"action": "clear_cache"}, None, None); time.sleep(0.3)
        pre = None
        if arm == "rootwarm": g = start_game(); wait(lambda: g.current_node.analysis_complete)
        if arm == "full": pre = first()
        r = first(); r["pre"] = pre; res[arm].append(r)
        json.dump(res, open(out, "w"))
for arm, r in res.items():
    m = lambda k: sum(x[k] for x in r) / len(r)
    print(arm, "root %.2f gen %.2f total %.2f" % (m("root"), m("gen"), m("root") + m("gen")), [(x["pre"]["move"] + ">" if x["pre"] else "") + x["move"] for x in r])
for arm in res:
    for x in res[arm][:2]: print(arm, x["move"], x["cands"]); print("\n".join(x["scores"]))
E.shutdown(finish=False)
