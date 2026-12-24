"""13路（19路）の空の盤の黒番の初手: 先に何も読まない（cold）・本番と同じ準備 warm_first_move を済ませておく（warm）の時間と、手の選ばれる確率。

使い方: python first13.py <katrain のルート> <出力.json> <回数> [<路数 13|19>]
初手は 9段の手の確率で選ぶ（opening_humanstyle_moves）ので、選んだ手ではなく、選択に渡る重みの分布を比べる。
"""
import atexit, itertools, json, os, sys, time
os.environ["KIVY_NO_ARGS"] = "1"
root, out, reps = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, root)
import katrain.core.ai as A
from katrain.core.board_watch import apply_game_watch_flags, board_sgf
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN
from katrain.core.engine import KataGoEngine
from katrain.core.first_move_warmup import warm_first_move
from katrain.core.game import Game, KaTrainSGF
from katrain_debug.katrain_stub import KaTrainStub
SIDE = int(sys.argv[4]) if len(sys.argv) > 4 else 13
MODE = "ai:enigma%dplus" % SIDE
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=1, quiet=True)
E = KataGoEngine(stub, stub.config("engine")); atexit.register(E.shutdown, finish=False)
settings, seen = stub.config("ai/" + MODE), []
pick = A.weighted_selection_without_replacement
A.weighted_selection_without_replacement = lambda items, n: seen.append(items) or pick(items, n)
def wait(fn, lim=60):
    t = time.time()
    while not fn():
        time.sleep(0.001); E.check_alive(exception_if_dead=True); assert time.time() - t < lim
def first():
    t0 = time.time()
    g = Game(stub, E, move_tree=KaTrainSGF.parse_sgf(board_sgf([[None] * SIDE for _ in range(SIDE)], 7.0, "chinese", "B")))
    apply_game_watch_flags(g, stub.config("board_watch")); wait(lambda: g.current_node.analysis_complete); t1 = time.time()
    seen.clear(); n = len(stub.logs); move, _ = A.STRATEGY_REGISTRY[MODE](g, settings).generate_move(); t2 = time.time(); wait(E.is_idle)
    items = seen[-1] if seen else []; total = sum(w for _, w in items) or 1
    return dict(root=t1 - t0, gen=t2 - t1, move=move.gtp(), lead=g.current_node.score,
                probs={m.gtp(): w / total for m, w in items}, natural=any("Natural: played" in str(m) for m, _ in stub.logs[n:]))
E.prefer_board_len(SIDE); wait(lambda: E.nn_board_len == SIDE)
for bw, info in (("B", (PLAYER_AI, MODE)), ("W", (PLAYER_HUMAN, ""))): stub.players_info[bw].update(*info)  # 「序盤を速く打つ」の条件
first()
res, prep = {"cold": [], "warm": []}, []
for k in range(reps):
    for arm in res:
        E.on_new_game(); E.send_query({"action": "clear_cache"}, None, None); time.sleep(0.3)
        if arm == "warm":
            t = time.time(); assert warm_first_move(stub, E, MODE, "chinese", 7.0, settings, lambda: True); prep.append(time.time() - t)
        res[arm].append(first()); json.dump(res, open(out, "w"))
for arm, r in res.items():
    m = lambda k: sum(x[k] for x in r) / len(r)
    print(arm, "root %.2f gen %.2f total %.2f lead %.2f" % (m("root"), m("gen"), m("root") + m("gen"), m("lead")), "candidates", [len(x["probs"]) for x in r], [x["move"] + ("*" if x["natural"] else "") + " %.2f" % x["gen"] for x in r])
print("warm-up took %.2f" % (sum(prep) / len(prep)))
tv = lambda a, b: sum(abs(a["probs"].get(k, 0) - b["probs"].get(k, 0)) for k in {*a["probs"], *b["probs"]}) / 2
avg = lambda pairs: (lambda v: "mean %.4f max %.4f" % (sum(v) / len(v), max(v)))([tv(a, b) for a, b in pairs])
print("probability moved between runs: cold-cold", avg(itertools.combinations(res["cold"], 2)), "| cold-warm", avg(itertools.product(res["cold"], res["warm"])), "| warm-warm", avg(itertools.combinations(res["warm"], 2)))
E.shutdown(finish=False)
