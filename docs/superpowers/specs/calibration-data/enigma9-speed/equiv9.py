"""難解＋9路: 旧 ai.py と新 ai.py に同じ解析結果を渡して、手・理由・輪の情報・判断のログが一致するかを見る（KataGo を使う）。
先読みを始めた印の行（Ponder:）は、始める時期を変えたので比べない。

旧版を走らせて追加クエリの結果を全部記録し、新版へ同じ結果を返す（探索の揺れが入らない）。相手を人間にして先読みも動かす:
先読みのクエリ（優先度が負）は両版とも答えずに数えるだけ＝先読みが選ぶ手に関わらないことも一緒に確かめる。
使い方: python equiv9.py <旧 ai.py> <出力.json> <間隔> <sgf> ...
"""
import atexit, copy, importlib.util, json, os, random, sys, time
from collections import defaultdict, deque
os.environ["KIVY_NO_ARGS"] = "1"; sys.path.insert(0, os.getcwd())
import katrain.core.ai as new
from katrain.core.constants import PLAYER_AI, PLAYER_HUMAN
from katrain.core.engine import KataGoEngine
from katrain.core.game import BaseGame, Game, GameNode
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import load_sgf_to_move
spec = importlib.util.spec_from_file_location("old_ai", sys.argv[1]); old = importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
assert not hasattr(old.Enigma9PlusStrategy, "PONDER_EXTRA_WAVE2") and new.Enigma9PlusStrategy.PONDER_EXTRA_WAVE2 == 3
out, step, files = sys.argv[2], int(sys.argv[3]), sys.argv[4:]
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=1, quiet=True)
E = KataGoEngine(stub, stub.config("engine")); atexit.register(E.shutdown, finish=False)
def wait(fn, lim=60):
    t = time.time()
    while not fn(): time.sleep(0.002); E.check_alive(exception_if_dead=True); assert time.time() - t < lim
E.prefer_board_len(9); wait(lambda: E.nn_board_len == 9)
class Proxy:
    def __init__(self, record=None, replay=None): self.record, self.replay, self.n, self.missing, self.ponder = record, replay, 0, 0, []
    def __getattr__(self, name): return getattr(E, name)
    def request_analysis(self, node, callback, error_callback=None, next_move=None, visits=None, priority=0, **kw):
        if priority < 0: self.ponder.append(node); return
        key = json.dumps([next_move and [next_move.player, next_move.gtp()], visits, kw], sort_keys=True, default=str); self.n += 1
        if self.replay is not None:
            if self.replay[key]: callback(copy.deepcopy(self.replay[key].popleft()), False); return
            self.missing += 1
        def done(a, partial):
            if not partial and self.record is not None: self.record[key].append(copy.deepcopy(a))
            callback(a, partial)
        E.request_analysis(node, callback=done, error_callback=error_callback, next_move=next_move, visits=visits, priority=priority, **kw)
def run(mod, g, proxy, settings, sticky):
    g._enigma9plus_endgame = sticky; g.engines = {"B": proxy, "W": proxy}; random.seed(1); n0 = len(stub.logs)
    s = mod.Enigma9PlusStrategy(g, dict(settings)); move, why = s.generate_move()
    logs = [str(m) for m, _ in stub.logs[n0:]]; g._enigma_ponder_gen = getattr(g, "_enigma_ponder_gen", 0) + 1; g._enigma_ponder = g._enigma_ponder_owner = None
    time.sleep(0.15); g.engines = {"B": E, "W": E}
    return dict(move=move.gtp(), why=why, ring=s.ring_decision, logs=[m for m in logs if m.startswith("[Enigma") and "Initializing" not in m and "着手決定に" not in m and " Ponder: " not in m])
rows, settings = [], stub.config("ai/ai:enigma9plus")
for path in files:
    node = load_sgf_to_move(path, 0); km, moves = node.root.komi, []
    while node.children: node = node.children[0]; moves.append(node.move)
    g = Game(stub, E, move_tree=GameNode(properties={"SZ": 9, "RU": "chinese", "KM": km})); stub.game = g
    for d, mv in enumerate(moves):
        if d % step == len(path) % step or d == 0:
            cn = g.current_node; ai = cn.next_player
            stub.players_info[ai].update(PLAYER_AI, "ai:enigma9plus"); stub.players_info["W" if ai == "B" else "B"].update(PLAYER_HUMAN)
            if not cn.analysis_complete: cn.analyze(E)
            wait(lambda: cn.analysis_complete and E.is_idle())
            sticky, rec = getattr(g, "_enigma9plus_endgame", False), defaultdict(deque)
            a = run(old, g, Proxy(record=rec), settings, sticky); end = g._enigma9plus_endgame if hasattr(g, "_enigma9plus_endgame") else None
            p = Proxy(replay=rec); b = run(new, g, p, settings, sticky); left = sum(map(len, rec.values()))
            ok = a == b and p.missing == 0 and left == 0
            rows.append(dict(f=os.path.basename(path), d=d, ok=ok, missing=p.missing, left=left, move=a["move"], new=b["move"], confirm=any("Confirm " in m for m in a["logs"]), again=any("choosing again" in m for m in a["logs"]), logs=len(a["logs"]), best=cn.candidate_moves[0]["move"]))
            if not ok:
                print("DIFF", rows[-1], "keys", [k for k in a if a[k] != b[k]], "same log lines ignoring order:", sorted(a["logs"]) == sorted(b["logs"]), flush=True)
                for x, y in [(x, y) for x, y in zip(a["logs"], b["logs"]) if x != y][:2]: print("  old", ascii(x)[:230], "\n  new", ascii(y)[:230], flush=True)
                for k in ("why", "ring"):
                    if a[k] != b[k]: print("  ", k, ascii(a[k])[:300], "\n  ", k, ascii(b[k])[:300], flush=True)
            json.dump(rows, open(out, "w")); del stub.logs[:]
        BaseGame.play(g, mv, ignore_ko=True)
print("positions", len(rows), "same", sum(r["ok"] for r in rows), "not best", sum(r["move"] != r["best"] for r in rows), "confirmed", sum(r["confirm"] for r in rows), "chosen again", sum(r["again"] for r in rows), "missing", sum(r["missing"] for r in rows)); E.shutdown(finish=False)
