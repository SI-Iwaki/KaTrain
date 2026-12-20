"""実戦の局面で、床の判定が「読んだ後」の旧版 ai.py と「読む前」の新版を比べる（KataGo を使う）。

1. 旧版を走らせて追加クエリの結果を全部記録し、新版に**同じ結果**を渡して選ぶ手を照合する（探索の揺れが入らない）
2. NN キャッシュを空にして通常解析だけ温め直した状態から、両版の generate_move の時間を測る（順番は局面ごとに入れ替え）
使い方: python replay_equiv.py <旧版 ai.py> <出力.json> <間隔> <sgf> ...   （リポジトリのルート・KaTrain を閉じて）
設定は ~/.katrain/config.json のまま（読むだけ）。
"""
import atexit
import copy
import importlib.util
import json
import os
import random
import statistics as st
import sys
import time
from collections import Counter, defaultdict, deque

os.environ["KIVY_NO_ARGS"] = "1"
sys.path.insert(0, os.getcwd())
import katrain.core.ai as new  # noqa: E402
from katrain.core.engine import KataGoEngine  # noqa: E402
from katrain.core.game import BaseGame, Game, GameNode  # noqa: E402
from katrain.core.move_difficulty import classify_ring_difficulty  # noqa: E402
from katrain_debug.katrain_stub import KaTrainStub  # noqa: E402
from katrain_debug.runner import load_sgf_to_move  # noqa: E402

spec = importlib.util.spec_from_file_location("old_ai", sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
out_path, step, files = sys.argv[2], int(sys.argv[3]), sys.argv[4:]
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=1, quiet=True)
engine = KataGoEngine(stub, stub.config("engine"))
atexit.register(engine.shutdown, finish=False)  # 途中で落ちても katago.exe を残さない


def wait(fn):
    while not fn():
        time.sleep(0.002)
        engine.check_alive(exception_if_dead=True)


class Proxy:
    """追加クエリの数を数え、record に結果を貯める／replay から同じ結果を返す。"""

    def __init__(self, record=None, replay=None):
        self.record, self.replay, self.n, self.visits, self.missing = record, replay, 0, 0, 0

    def __getattr__(self, name):
        return getattr(engine, name)

    def request_analysis(self, node, callback, error_callback=None, next_move=None, visits=None, priority=0, **kw):
        key = json.dumps([next_move and [next_move.player, next_move.gtp()], visits, kw], sort_keys=True, default=str)
        self.n += 1
        self.visits += visits or 2500
        if self.replay is not None:
            if self.replay[key]:
                callback(copy.deepcopy(self.replay[key].popleft()), False)
                return
            self.missing += 1

        def done(a, partial):
            if not partial and self.record is not None:
                self.record[key].append(copy.deepcopy(a))
            callback(a, partial)

        engine.request_analysis(node, callback=done, error_callback=error_callback, next_move=next_move,
                                visits=visits, priority=priority, **kw)


def rewarm(cn):
    wait(engine.is_idle)
    engine.send_query({"action": "clear_cache"}, None, None)
    time.sleep(0.05)
    got = []
    engine.request_analysis(cn, callback=lambda a, p: None if p else got.append(1), error_callback=lambda a: got.append(0))
    wait(lambda: got and engine.is_idle())


SKIP = ("着手決定に", "own hp", "Natural: none", "Initializing")


def run(mod, game, proxy, settings, cls):
    """1 手ぶん。sticky な状態は呼ぶ前に戻しておくこと。"""
    game.engines = {"B": proxy, "W": proxy}
    random.seed(1)
    n0 = len(stub.logs)
    t = time.time()
    s = getattr(mod, cls)(game, dict(settings))
    move, thoughts = s.generate_move()
    secs = time.time() - t
    logs = [str(m) for m, _l in stub.logs[n0:]]
    game.engines = {"B": engine, "W": engine}
    floored = sum("own hp" in m and " Drop " in m for m in logs)
    return dict(move=move.gtp(), thoughts=thoughts, ring=s.ring_decision, secs=secs, floored=floored,
                logs=[m for m in logs if m.startswith("[Enigma") and not any(w in m for w in SKIP)])


rows = []
for path in files:
    last, node = load_sgf_to_move(path, 0), None
    moves = []
    node = last
    while node.children:
        node = node.children[0]
        moves.append(node.move)
    size = last.board_size[0]
    cls, mode, start = ("Enigma19PlusStrategy", "ai:enigma19plus", 12) if size == 19 else ("Enigma13PlusStrategy", "ai:enigma13plus", 18)
    settings = stub.config("ai/" + mode)
    game = Game(stub, engine, move_tree=GameNode(properties={"SZ": size, "RU": "japanese" if size == 19 else "chinese", "KM": 6.5}))
    stub.game = game
    flag = f"_{getattr(new, cls).KEY_PREFIX}_endgame"
    for d, mv in enumerate(moves):
        if d >= start and (d - start) % step == 0:
            cn = game.current_node
            if not cn.analysis_complete:
                cn.analyze(engine)
            wait(lambda: cn.analysis_complete and engine.is_idle())
            sticky = getattr(game, flag, False)
            res, recs = {}, defaultdict(deque)
            for arm in (("old", "new") if len(rows) % 2 == 0 else ("new", "old")):
                rewarm(cn)
                setattr(game, flag, sticky)
                proxy = Proxy(record=recs if arm == "old" else None)
                res[arm] = run(old if arm == "old" else new, game, proxy, settings, cls)
                res[arm].update(n=proxy.n, visits=proxy.visits)
            setattr(game, flag, sticky)
            hp_key = next((k for k in recs if '"humanSLProfile"' in k and k.startswith("[null")), None)
            hp = recs[hp_key][0]["humanPolicy"] if hp_key else None
            proxy = Proxy(replay=recs)
            rep = run(new, game, proxy, settings, cls)
            kind = None
            if hp:
                kind, _info = classify_ring_difficulty(list(cn.analysis["moves"].values()), cn.candidate_moves, hp,
                                                       res["old"]["move"], cn.next_player, cn.board_size)
            same = all(rep[k] == res["old"][k] for k in ("move", "thoughts", "ring", "floored"))
            logs_same = rep["logs"] == res["old"]["logs"]
            rows.append(dict(f=os.path.basename(path), size=size, d=d, kind=kind, same=same, logs_same=logs_same,
                             missing=proxy.missing, best=cn.candidate_moves[0]["move"], replay=rep["move"],
                             ring=rep["ring"],
                             **{f"{a}_{k}": res[a][k] for a in ("old", "new") for k in ("move", "secs", "n", "visits", "floored")}))
            if not (same and logs_same) or proxy.missing:
                print("DIFF", rows[-1], flush=True)
                for x, y in zip(res["old"]["logs"], rep["logs"]):
                    if x != y:
                        print("  old", ascii(x)[:220], "\n  new", ascii(y)[:220], flush=True)
                        break
            json.dump(rows, open(out_path, "w"))
            del stub.logs[:]
        BaseGame.play(game, mv, ignore_ko=True)  # 測らない手番は解析しない
    print(os.path.basename(path), "done", len(rows), flush=True)
q = lambda xs: "med %.2f p90 %.2f max %.2f" % (st.median(xs), sorted(xs)[int(len(xs) * 0.9)], max(xs)) if xs else "-"  # noqa: E731
for size in (13, 19):
    R = [r for r in rows if r["size"] == size]
    if not R:
        continue
    print(f"== {size}: positions {len(R)} | same decision {sum(r['same'] for r in R)} same logs {sum(r['logs_same'] for r in R)} "
          f"missing {sum(r['missing'] for r in R)} | kinds {dict(Counter(r['ring']['kind'] for r in R))}")
    print(f"   live best-move matches old {sum(r['old_move'] == r['best'] for r in R)} new {sum(r['new_move'] == r['best'] for r in R)}"
          f" | live moves equal {sum(r['old_move'] == r['new_move'] for r in R)}")
    for kind in ("obvious", "normal", "hard", None):
        s = [r for r in R if r["kind"] == kind]
        if s:
            print(f"   {str(kind):8s} n={len(s):3d} old {q([r['old_secs'] for r in s])} | new {q([r['new_secs'] for r in s])} | "
                  f"queries {sum(r['old_n'] for r in s)} -> {sum(r['new_n'] for r in s)}")
    z = [r for r in R if r["old_floored"] == 0 and r["old_n"] > 1]
    print(f"   turns with nothing floored n={len(z)} old {q([r['old_secs'] for r in z])} | new {q([r['new_secs'] for r in z])}")
    print(f"   slower by >0.1s: {sum(r['new_secs'] > r['old_secs'] + 0.1 for r in R)}")
