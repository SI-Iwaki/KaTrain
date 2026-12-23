"""難解＋13路: 子局面を読まずに決めた手番の後の先読み（own_first）の頻度と、次の手番の着手時間への効果を測る。

scan : 空の盤から相手 = humanSL 9段の確率で引いた手と 1 局打ち、先読みが始まらない手番（direct）を集める（時間は測らない・並列可）
time : 集めた手番ごとに、同じ局面・同じ相手の応手で、先読みなし(off)と、あり(on)の次の手番の時間を測る（1 プロセスだけで走らせる）
使い方: python direct13.py scan <出力.json> <AIの色> <seed>
        python direct13.py time <出力.json> <相手の考慮秒> <scan の json> ...
        python direct13.py report <time の json> ...
"""
import json, statistics as st, sys

if sys.argv[1] == "report":
    for f in sys.argv[2:]:
        rows = json.load(open(f))
        print(f, "cases", len(rows))
        for name, g in (("all", lambda r: True), ("handoff next", lambda r: r["d"] + 2 < 18), ("later", lambda r: r["d"] + 2 >= 18)):
            rs = [r for r in rows if g(r)]
            if not rs: continue
            d = [r["on"]["t"] - r["off"]["t"] for r in rs]
            ci = 1.96 * st.stdev(d) / len(d) ** 0.5 if len(d) > 1 else 0
            print(f"  {name:12s} n={len(rs)} off mean {st.mean(r['off']['t'] for r in rs):.2f} max {max(r['off']['t'] for r in rs):.2f} | on mean {st.mean(r['on']['t'] for r in rs):.2f} max {max(r['on']['t'] for r in rs):.2f}"
                  f" | diff {st.mean(d):+.2f} +- {ci:.2f} slower {sum(x > 0.1 for x in d)} | own full off {sum(r['off']['own'] >= 2500 for r in rs)} on {sum(r['on']['own'] >= 2500 for r in rs)} | same next move {sum(r['on']['next'] == r['off']['next'] for r in rs)}")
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

S, MODE = A.Enigma13PlusStrategy, "ai:enigma13plus"
stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=1, quiet=True)
E = KataGoEngine(stub, stub.config("engine")); atexit.register(E.shutdown, finish=False)
def wait(fn, lim=60):
    t = time.time()
    while not fn():
        time.sleep(0.001); E.check_alive(exception_if_dead=True); assert time.time() - t < lim
E.prefer_board_len(13); wait(lambda: E.nn_board_len == 13)
if "_generate_move" in S.__dict__: del S._generate_move  # direct/ponder-after-direct.patch を当てたコードでも基底の動きで測る
def new_game(ai):
    g = Game(stub, E, move_tree=GameNode(properties={"SZ": 13, "RU": "chinese", "KM": 7.0})); stub.game = g
    stub.players_info[ai].update(PLAYER_AI, MODE); stub.players_info["W" if ai == "B" else "B"].update(PLAYER_HUMAN)
    return g
def human_move(g, rng):
    cn, got = g.current_node, []
    E.request_analysis(cn, callback=lambda a, p: None if p else got.append(a), visits=1, priority=20000, ownership=False,
                       extra_settings={"humanSLProfile": "rank_9d", "ignorePreRootHistory": False})
    wait(lambda: got)
    pts = [(i, v) for i, v in enumerate(got[0]["humanPolicy"][:169]) if v >= 0.01]
    if not pts: return None
    i = rng.choices([p[0] for p in pts], [p[1] for p in pts])[0]
    return Move((i % 13, 12 - i // 13), player=cn.next_player)
def decide(g):
    """1 手決める。先読みを頼んだときに相手の応手データがあったか・選んだ手の子局面を読んでいたかも返す。"""
    asked, start = [], A.Enigma9Strategy._start_ponder
    def spy(self, gtp, probe, player, own_first=False):
        asked.append((bool(((probe or {}).get("hp") or {}).get("humanPolicy")), own_first))
        return start(self, gtp, probe, player, own_first)
    A.Enigma9Strategy._start_ponder = spy
    try:
        s = S(g, stub.config("ai/" + MODE)); mv, why = s.generate_move()
    finally: A.Enigma9Strategy._start_ponder = start
    p = (getattr(s, "_turn_probe_cache", None) or {}).get(mv.gtp()) or {}
    return mv, str(why)[:140], any(a[0] for a in asked), any(a[1] for a in asked), bool((p.get("hp") or {}).get("humanPolicy"))
if sys.argv[1] == "scan":
    out, ai, seed = sys.argv[2], sys.argv[3], int(sys.argv[4]); rng = random.Random(seed); random.seed(seed)
    g, cases, turns = new_game(ai), [], 0
    wait(lambda: g.current_node.analysis_complete); apply_game_watch_flags(g, stub.config("board_watch")); g.board_watch_active = True
    pend = None
    while g.current_node.depth < 120:
        cn = g.current_node; wait(lambda: cn.analysis_complete)
        if cn.next_player == ai:
            sticky = bool(getattr(g, "_enigma13plus_endgame", False)); mv, why, pondered, _, cached = decide(g)
            if mv.is_pass: break
            turns += 1; g.play(mv, ignore_ko=True)
            if not pondered: pend = dict(d=cn.depth, moves=[[n.move.player, n.move.gtp()] for n in cn.nodes_from_root if n.move], mv=mv.gtp(), why=why, cached=cached, sticky=sticky)
        else:
            mv = human_move(g, rng)
            if mv is None: break
            g.play(mv, ignore_ko=True)
            if pend: cases.append({**pend, "reply": mv.gtp()}); pend = None
        json.dump(dict(ai=ai, seed=seed, turns=turns, cases=cases), open(out, "w"))
    print("scan", ai, seed, "turns", turns, "direct", len(cases), "of which cached", sum(c["cached"] for c in cases), "moves", [c["d"] for c in cases], flush=True)
else:
    out, think = sys.argv[2], float(sys.argv[3]); rows = []
    cases = [dict(c, ai=x["ai"], seed=x["seed"]) for f in sys.argv[4:] for x in [json.load(open(f))] for c in x["cases"]]
    for k, c in enumerate(cases):
        res = {}
        for name in (("off", "on") if k % 2 else ("on", "off")):
            wait(E.is_idle); E.on_new_game(); E.send_query({"action": "clear_cache"}, None, None); time.sleep(0.3)
            g = new_game(c["ai"])
            for p, m in c["moves"]: BaseGame.play(g, Move.from_gtp(m, player=p), ignore_ko=True)
            cn = g.current_node; g._enigma13plus_endgame = c["sticky"]; cn.analyze(E); wait(lambda: cn.analysis_complete and E.is_idle())
            apply_game_watch_flags(g, stub.config("board_watch")); g.board_watch_active = True
            # 今の手番は、記録した手を打って先読みの始め方だけを再現する（決め直すと探索の揺れで別の手になる）
            s = S(g, stub.config("ai/" + MODE)); mv = Move.from_gtp(c["mv"], player=c["ai"])
            s._cancel_ponder()
            if name == "on": s._start_ponder(mv.gtp(), None, c["ai"], own_first=True)
            g.play(mv, ignore_ko=True); own = g.current_node; time.sleep(think)
            t0 = time.time(); g.play(Move.from_gtp(c["reply"], player="W" if c["ai"] == "B" else "B"), ignore_ko=True)
            cn = g.current_node; wait(lambda: cn.analysis_complete); t1 = time.time(); random.seed(1)
            nxt = decide(g)[0]; t2 = time.time()
            res[name] = dict(t=t2 - t0, root=t1 - t0, gen=t2 - t1, own=own.analysis["root"]["visits"], next=nxt.gtp())
            g._stop_enigma_ponder()
        rows.append(dict(d=c["d"], ai=c["ai"], seed=c["seed"], cached=c["cached"], **res)); json.dump(rows, open(out, "w")); del stub.logs[:]
    print("time", think, "cases", len(rows), flush=True)
E.shutdown(finish=False)
