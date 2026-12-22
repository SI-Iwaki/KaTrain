"""難解＋9路: 盤面監視と同じ流れ（相手の着手 -> 通常解析 -> 着手決定 -> 先読み）の時間を測る。1プロセス=1アーム=1局。

使い方: python flow9.py <katrain のルート> <old|new|new19|newlate> <出力.json> <THINK秒> <AIの色> <seed> <手番数> [<sgf> <開始手数>]
newlate = 9路用への切り替えを対局の開始と同時に始める（準備が初手に間に合わない場合）。
new19 = 新しいコードで NN バッファだけ 19路のまま（先読みの変更だけの効果を分ける）。
"""
import atexit, json, os, random, sys, time
os.environ["KIVY_NO_ARGS"] = "1"
root, arm, out, think, ai, seed, turns = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5], int(sys.argv[6]), int(sys.argv[7])
sys.path.insert(0, root)
import katrain.core.ai as A
from katrain.core.board_watch import apply_game_watch_flags
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN
from katrain.core.engine import KataGoEngine
from katrain.core.game import Game, GameNode
from katrain.core.sgf_parser import Move
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import load_sgf_to_move
from katrain.core.game import BaseGame
where = os.path.normcase(os.path.abspath(A.__file__)); assert where.startswith(os.path.normcase(os.path.abspath(root))), where
assert hasattr(KataGoEngine, "prefer_board_len") == (arm != "old"), "arm mismatch"
MODE = "ai:enigma9plus"
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=1, quiet=True)
E = KataGoEngine(stub, stub.config("engine")); atexit.register(E.shutdown, finish=False)
def wait(fn, lim=60):
    t = time.time()
    while not fn():
        time.sleep(0.001); E.check_alive(exception_if_dead=True); assert time.time() - t < lim
settings = stub.config("ai/" + MODE); opp = "W" if ai == "B" else "B"
warmed = None; rng = random.Random(seed); random.seed(seed)
def human_move(g):
    cn, got = g.current_node, []
    E.request_analysis(cn, callback=lambda a, p: None if p else got.append(a), visits=1, priority=20000, ownership=False,
                       extra_settings={"humanSLProfile": "rank_9d", "ignorePreRootHistory": False})
    wait(lambda: got)
    hp = got[0]["humanPolicy"]; pts = [(i, v) for i, v in enumerate(hp[:81]) if v >= 0.01]
    if not pts: return None
    i = rng.choices([p[0] for p in pts], [p[1] for p in pts])[0]
    return Move((i % 9, 8 - i // 9), player=cn.next_player)
warm = GameNode(properties={"SZ": 9, "RU": "chinese", "KM": 7.0}); warm.analyze(E); wait(lambda: warm.analysis_complete)
if arm == "new":
    E.prefer_board_len(9); wait(lambda: E.nn_board_len == 9); w = GameNode(properties={"SZ": 9, "RU": "japanese", "KM": 6.5}); w.analyze(E); wait(lambda: w.analysis_complete)
wait(E.is_idle); E.send_query({"action": "clear_cache"}, None, None); time.sleep(0.5)
stub.players_info[ai].update(PLAYER_AI, MODE); stub.players_info[opp].update(PLAYER_HUMAN)
rows, prev, opening = [], None, []
if len(sys.argv) > 9:
    node = load_sgf_to_move(sys.argv[8], 0)
    while node.children and len(opening) < int(sys.argv[9]): node = node.children[0]; opening.append(node.move)
t0 = time.time()
g = Game(stub, E, move_tree=GameNode(properties={"SZ": 9, "RU": "chinese", "KM": 7.0})); stub.game = g
if arm == "newlate": E.prefer_board_len(9)
for mv in opening: BaseGame.play(g, mv, ignore_ko=True)
if opening: g.current_node.analyze(E); wait(lambda: g.current_node.analysis_complete and E.is_idle()); t0 = time.time()
apply_game_watch_flags(g, stub.config("board_watch"))
if ai == "W" and not opening:
    wait(lambda: g.current_node.analysis_complete)
for k in range(turns):
    if g.current_node.next_player == opp:
        time.sleep(think); warmed = any('Ponder: warming' in str(m) and str(m).endswith(' to ' + rows[-1]['move']) for m, _ in stub.logs[n1:]) if rows else None; mv = human_move(g)
        if mv is None: break
        t0 = time.time(); g.play(mv, ignore_ko=True)
    cn = g.current_node; wait(lambda: cn.analysis_complete); t1 = time.time(); n0 = len(stub.logs)
    s = getattr(A, "Enigma9PlusStrategy")(g, settings); move, why = s.generate_move(); t2 = time.time()
    logs = [str(m) for m, _ in stub.logs[n0:]]
    probes = sum("next_move" in m or "Probe " in m for m in logs); conf = any("Confirm " in m for m in logs)
    if move.is_pass: break
    n1 = n0; g.play(move, ignore_ko=True)
    kind = "probe" if getattr(s, "_turn_probe_cache", None) else "direct"
    rows.append(dict(arm=arm, think=think, ai=ai, seed=seed, d=cn.depth, root=t1 - t0, gen=t2 - t1, kind=kind, confirm=conf, prev=prev, warmed=warmed, move=move.gtp(), nn=getattr(E, "nn_board_len", 19)))
    prev = kind
    json.dump(rows, open(out, "w"))
tot = [r["root"] + r["gen"] for r in rows]
print(arm, ai, seed, "n", len(rows), "first %.2f" % tot[0], "rest mean %.2f" % (sum(tot[1:]) / max(1, len(tot) - 1)), "max %.2f" % max(tot[1:]), flush=True)
E.shutdown(finish=False)
