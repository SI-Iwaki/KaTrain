"""難解＋13路: 盤面監視と同じ流れ（相手の着手 -> 通常解析 -> 着手決定 -> 先読み）の時間を、同じコードで NN バッファだけ変えて測る。

使い方: python flow13.py <19|13> <出力.json> <相手の考慮秒> <手番数> <開始手数,...> <sgf> ...
        python flow13.py report <json> ...
各 sgf の各開始手数から、相手 = humanSL 9段の確率で引いた手（種は sgf と開始手数で固定）と打ち継ぐ。
"""
import json, statistics as st, sys

if sys.argv[1] == "report":
    rows = [r for f in sys.argv[2:] for r in json.load(open(f))]
    def line(name, f):
        for side in (19, 13):
            t = sorted(r["root"] + r["gen"] for r in rows if r["nn"] == side and f(r))
            if t:
                print(f"{name:24s} buffer {side}: n={len(t):3d} mean {st.mean(t):.2f} median {st.median(t):.2f} p90 {t[int(len(t) * 0.9)]:.2f} max {t[-1]:.2f}")
    for s in sorted({r["start"] for r in rows}):
        line(f"from move {s}", lambda r: r["start"] == s and r["prev"])
    line("first turn", lambda r: not r["prev"])
    line("all but first", lambda r: r["prev"])
    for a in ("probe", "direct"):
        for b in ("probe", "direct"):
            line(f"{b} after {a}", lambda r: r["kind"] == b and r["prev"] == a)
    sys.exit()
import atexit, os, random, time
os.environ["KIVY_NO_ARGS"] = "1"
sys.path.insert(0, os.getcwd())
import katrain.core.ai as A
from katrain.core.board_watch import apply_game_watch_flags
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN
from katrain.core.engine import KataGoEngine
from katrain.core.game import BaseGame, Game, GameNode
from katrain.core.sgf_parser import Move
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import load_sgf_to_move

side, out, think, turns = int(sys.argv[1]), sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
starts, files, MODE = [int(s) for s in sys.argv[5].split(",")], sys.argv[6:], "ai:enigma13plus"
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=1, quiet=True)
E = KataGoEngine(stub, stub.config("engine")); atexit.register(E.shutdown, finish=False)
def wait(fn, lim=60):
    t = time.time()
    while not fn():
        time.sleep(0.001); E.check_alive(exception_if_dead=True); assert time.time() - t < lim
def human_move(g, rng):
    cn, got = g.current_node, []
    E.request_analysis(cn, callback=lambda a, p: None if p else got.append(a), visits=1, priority=20000, ownership=False,
                       extra_settings={"humanSLProfile": "rank_9d", "ignorePreRootHistory": False})
    wait(lambda: got)
    pts = [(i, v) for i, v in enumerate(got[0]["humanPolicy"][:169]) if v >= 0.01]
    if not pts: return None
    i = rng.choices([p[0] for p in pts], [p[1] for p in pts])[0]
    return Move((i % 13, 12 - i // 13), player=cn.next_player)
if side == 13: E.prefer_board_len(13); wait(lambda: E.nn_board_len == 13)
assert E.nn_board_len == side
w = GameNode(properties={"SZ": 13, "RU": "chinese", "KM": 7.0}); w.analyze(E); wait(lambda: w.analysis_complete)
rows = []
for path in files:
    for start in starts:
        node, moves = load_sgf_to_move(path, 0), []
        while node.children and len(moves) < start: node = node.children[0]; moves.append(node.move)
        if len(moves) < start: continue
        rng = random.Random(f"{os.path.basename(path)}{start}"); random.seed(start)
        wait(E.is_idle); E.send_query({"action": "clear_cache"}, None, None); time.sleep(0.3)
        g = Game(stub, E, move_tree=GameNode(properties={"SZ": 13, "RU": "chinese", "KM": 7.0})); stub.game = g
        for mv in moves: BaseGame.play(g, mv, ignore_ko=True)
        opp = g.current_node.next_player; ai = "W" if opp == "B" else "B"
        stub.players_info[ai].update(PLAYER_AI, MODE); stub.players_info[opp].update(PLAYER_HUMAN)
        g.current_node.analyze(E); wait(lambda: g.current_node.analysis_complete and E.is_idle())
        apply_game_watch_flags(g, stub.config("board_watch")); prev = None
        for k in range(turns):
            time.sleep(think); mv = human_move(g, rng)
            if mv is None: break
            t0 = time.time(); g.play(mv, ignore_ko=True)
            cn = g.current_node; wait(lambda: cn.analysis_complete); t1 = time.time()
            s = A.Enigma13PlusStrategy(g, stub.config("ai/" + MODE)); move, why = s.generate_move(); t2 = time.time()
            if move.is_pass: break
            probed = bool(getattr(s, "_turn_probe_cache", None))
            g.play(move, ignore_ko=True); kind = "probe" if probed else "direct"
            rows.append(dict(nn=E.nn_board_len, f=os.path.basename(path), start=start, d=cn.depth, root=t1 - t0, gen=t2 - t1, kind=kind, prev=prev,
                             own=cn.parent.analysis["root"]["visits"], move=move.gtp(), why=str(why)[:120]))
            prev = kind; json.dump(rows, open(out, "w"))
        g._cancel_enigma_ponder(Move(None, player=opp)); E.on_new_game(); del stub.logs[:]
print("done", side, len(rows), "nn", {r["nn"] for r in rows}); E.shutdown(finish=False)
