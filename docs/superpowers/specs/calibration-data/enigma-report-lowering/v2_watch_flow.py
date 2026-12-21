"""盤面監視の対局と同じ流れで、相手の着手 → 通常解析の完了 → 着手決定 の時間を旧版と新版で測る（KataGo を使う）。

難解＋第2世代 Task 5 用に `enigma-floor-first/watch_flow.py` を写し、各手番の経路（ring_decision）と
直前の AI の手番の経路（prev）を記録するようにしたもの。集計は v2_watch_flow_agg.py。

相手は humanSL 9段の手（先読みの先頭にならないよう確率どおりに引く）を THINK 秒後に打つ。両版の碁は途中から別々に進む。
使い方: python watch_flow.py <旧版 ai.py> <出力.json> <開始手数> <AI の手数> <sgf> ...   （リポジトリのルート・KaTrain を閉じて）
"""
import atexit
import importlib.util
import json
import os
import random
import statistics as st
import sys
import time

os.environ["KIVY_NO_ARGS"] = "1"
sys.path.insert(0, os.getcwd())
import katrain.core.ai as new  # noqa: E402
from katrain.core.board_watch import apply_game_watch_flags  # noqa: E402
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN  # noqa: E402
from katrain.core.engine import KataGoEngine  # noqa: E402
from katrain.core.game import BaseGame, Game, GameNode  # noqa: E402
from katrain.core.move_difficulty import ring_difficulty_of  # noqa: E402
from katrain.core.sgf_parser import Move  # noqa: E402
from katrain_debug.katrain_stub import KaTrainStub  # noqa: E402
from katrain_debug.runner import load_sgf_to_move  # noqa: E402

spec = importlib.util.spec_from_file_location("old_ai", sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
out_path, start, turns, files = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5:]
THINK, MODE, CLS = 3.0, "ai:enigma19plus", "Enigma19PlusStrategy"
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=0, quiet=True)
engine = KataGoEngine(stub, stub.config("engine"))
atexit.register(engine.shutdown, finish=False)
settings = stub.config("ai/" + MODE)


def wait(fn):
    while not fn():
        time.sleep(0.002)
        engine.check_alive(exception_if_dead=True)


def human_move(game, rng):
    """相手役の手: humanSL 9段の確率で引く（1% 未満は除く）。"""
    cn, got = game.current_node, []
    engine.request_analysis(cn, callback=lambda a, p: None if p else got.append(a), visits=1, priority=20000, ownership=False,
                            extra_settings={"humanSLProfile": "rank_9d", "ignorePreRootHistory": False})
    wait(lambda: got)
    size, hp = game.board_size[0], got[0]["humanPolicy"]
    pts = [(i, v) for i, v in enumerate(hp[: size * size]) if v >= 0.01]
    i = rng.choices([p[0] for p in pts], [p[1] for p in pts])[0]
    return Move((i % size, size - 1 - i // size), player=cn.next_player)


rows = []
for k, path in enumerate(files):
    moves, node = [], load_sgf_to_move(path, 0)
    while node.children and len(moves) < start:
        node = node.children[0]
        moves.append(node.move)
    opp = node.children[0].move.player  # 開始局面の手番＝相手役（白から始まる棋譜があるので手数の偶奇で決めない）
    ai = "W" if opp == "B" else "B"
    for arm in (("old", "new") if k % 2 == 0 else ("new", "old")):
        rng = random.Random(k)
        random.seed(k)
        wait(engine.is_idle)
        engine.send_query({"action": "clear_cache"}, None, None)
        time.sleep(0.3)
        stub.players_info[ai].update(PLAYER_AI, MODE)
        stub.players_info[opp].update(PLAYER_HUMAN)
        g = Game(stub, engine, move_tree=GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5}))
        stub.game = g
        apply_game_watch_flags(g, stub.config("board_watch"))
        for mv in moves:
            BaseGame.play(g, mv, ignore_ko=True)
        g.current_node.analyze(engine)
        wait(lambda: g.current_node.analysis_complete and engine.is_idle())
        prev = {}
        for _ in range(turns):
            mv = human_move(g, rng)
            time.sleep(THINK)
            t0 = time.time()
            g.play(mv, ignore_ko=True)
            cn = g.current_node
            wait(lambda: cn.analysis_complete)
            t1 = time.time()
            strat = getattr(old if arm == "old" else new, CLS)(g, settings)
            move, _why = strat.generate_move()
            rd = dict(getattr(strat, "ring_decision", None) or {})
            t2 = time.time()
            if move.is_pass:
                break
            played = g.play(move, ignore_ko=True)
            kind = ring_difficulty_of(played)[0]
            rows.append(dict(f=os.path.basename(path), arm=arm, d=cn.depth, root=t1 - t0, gen=t2 - t1, kind=kind,
                             same=ring_difficulty_of(played)[1].get("top") == ring_difficulty_of(played)[1].get("best"),
                             rd=rd, prev=prev))
            prev = rd
            json.dump(rows, open(out_path, "w"))
        print(os.path.basename(path), arm, "done", len(rows), flush=True)
q = lambda xs: "med %.2f p90 %.2f max %.2f" % (st.median(xs), sorted(xs)[int(len(xs) * 0.9)], max(xs))  # noqa: E731
for arm in ("old", "new"):
    for kind in ("obvious", "normal", "hard"):
        s = [r for r in rows if r["arm"] == arm and r["kind"] == kind]
        if s:
            print(f"{arm} {kind:8s} n={len(s):3d} total {q([r['root'] + r['gen'] for r in s])} | root {q([r['root'] for r in s])} | "
                  f"decide {q([r['gen'] for r in s])} | >=2s {sum(r['root'] + r['gen'] >= 2 for r in s)}")
