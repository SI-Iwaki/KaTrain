"""対局と同じ流れで AI の 1 手の時間を測る: 相手の着手（Game.play）→ 通常解析の完了 → generate_move。AI の手は棋譜どおりに進める。"""
import os, sys, glob, time, json, statistics as st
os.environ["KIVY_NO_ARGS"] = "1"; sys.path.insert(0, os.getcwd())
from katrain.core.ai import Enigma19PlusStrategy
from katrain.core.board_watch import apply_game_watch_flags
from katrain.core.constants import AI_ENIGMA_19_PLUS, PLAYER_AI, PLAYER_HUMAN
from katrain.core.engine import KataGoEngine
from katrain.core.game import Game, GameNode
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import load_sgf_to_move
THINK = 3.0; PLIES = 14; FAST = 12
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=0, quiet=True)
engine = KataGoEngine(stub, stub.config("engine")); settings = stub.config("ai/" + AI_ENIGMA_19_PLUS)
def wait(fn):
    while not fn(): time.sleep(0.002); engine.check_alive(exception_if_dead=True)
def new_game(ai, watch):
    stub.players_info[ai].update(PLAYER_AI, AI_ENIGMA_19_PLUS); stub.players_info["B" if ai == "W" else "W"].update(PLAYER_HUMAN)
    g = Game(stub, engine, move_tree=GameNode(properties={"SZ": 19, "RU": "japanese", "KM": 6.5}), analyze_fast=True); stub.game = g
    if watch: apply_game_watch_flags(g, stub.config("board_watch"))
    return g
def think():
    """相手の考慮時間: THINK 秒。先読み・補充まで全部終わってエンジンが空いたら（待っても結果は変わらないので）早めに切り上げる"""
    end = time.time() + THINK; idle = None
    while time.time() < end:
        idle = (idle or time.time()) if engine.is_idle() else None
        if idle and time.time() - idle > 0.7: return
        time.sleep(0.01)
g = new_game("B", False); wait(lambda: g.root.analysis_complete); Enigma19PlusStrategy(g, settings).generate_move()  # 暖機
files = sorted(glob.glob("docs/superpowers/specs/calibration-data/enigma-best-reduction/recon19/*.sgf"))[:4]
rows = []
for k, f in enumerate(files):
    moves = [n.move for n in load_sgf_to_move(f, PLIES).nodes_from_root[1:]]; ai = "BW"[k % 2]; moves = moves[: PLIES - (ai == "B")]  # 最後は AI の着手
    for watch in (True, False):
        for fast in (0, FAST):
            settings["enigma19plus_opening_fast_moves"] = fast
            wait(engine.is_idle); engine.send_query({"action": "clear_cache"}, None, None); time.sleep(0.3)
            g = new_game(ai, watch); started = time.time()
            for d, mv in enumerate(moves):
                if mv.player != ai:
                    if d: think()
                    started = time.time(); g.play(mv, ignore_ko=True); continue
                cn = g.current_node; wait(lambda: cn.analysis_complete); t1 = time.time()
                n0 = len(stub.logs); Enigma19PlusStrategy(g, settings).generate_move(); t2 = time.time()
                rows.append(dict(f=os.path.basename(f), ai=ai, watch=watch, fast=fast, d=d, root=t1 - started, gen=t2 - t1, log=[m for m, _l in stub.logs[n0:] if "Deficit: played" in m or "Natural: played" in m]))
                g.play(mv, ignore_ko=True)
            ended = time.time(); wait(lambda: (not g._opening_fast_nodes and engine.is_idle()) or time.time() - ended > 20)
            rows.append(dict(watch=watch, fast=fast, d=-1, backfill=time.time() - ended, visits=[n.root_visits for n in g.current_node.nodes_from_root[1:]], left=len(g._opening_fast_nodes)))
            print(os.path.basename(f), ai, watch, fast, "done", flush=True)
engine.shutdown(finish=False); json.dump(rows, open(sys.argv[1], "w"))
for watch in (True, False):
    for fast in (0, FAST):
        rs = [r for r in rows if r["watch"] == watch and r["fast"] == fast]
        print(f"watch={watch} fast={fast}")
        for lab, lo, hi in (("d0", 0, 0), ("d1-3", 1, 3), ("d4-11", 4, 11), ("d12+", 12, 99)):
            s = [r for r in rs if lo <= r["d"] <= hi]
            if s: t = [r["root"] + r["gen"] for r in s]; print(f"  {lab:6s} n={len(s):2d} total median {st.median(t):.2f} max {max(t):.2f} | root {st.median(r['root'] for r in s):.2f} gen {st.median(r['gen'] for r in s):.2f}")
        for r in rs:
            if r["d"] == -1: print("   left", r["left"], "min visits", min(r["visits"]), "backfill after last move", round(r["backfill"], 1), r["visits"])
