"""難解＋19路の序盤の差し替え（opening_natural_loss）が、実戦の序盤の手番でどれだけ替えるかを本物の戦略で選び直して数える（KataGo 起動あり）。

使い方: PYTHONIOENCODING=utf-8 PYTHONPATH=. python <このファイル> <recon_logs.py --size 19 の出力ディレクトリ> [--loss 1.0] [--until 12]
9段に委ねる帯（手数 < until）の AI の手番すべてが対象。委譲の手は引き直さず、解析し直した最善手を「委譲が最善手を選んだ」とみなして掛ける
（実戦でその手番に最善手を打っていたものだけを best played に数える）。標準出力は ASCII のみ。
"""
import argparse
import collections
import json
import os
import re
import time

os.environ["KIVY_NO_ARGS"] = "1"
ap = argparse.ArgumentParser()
ap.add_argument("recon")
ap.add_argument("--loss", type=float, default=1.0)
ap.add_argument("--until", type=int, default=12)
args = ap.parse_args()

from katrain.core.ai import STRATEGY_REGISTRY
from katrain.core.constants import AI_ENIGMA_19_PLUS, DATA_FOLDER
from katrain.core.engine import KataGoEngine
from katrain.core.sgf_parser import Move
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import DebugGame, load_sgf_to_move

stub = KaTrainStub(os.path.expanduser(os.path.join(DATA_FOLDER, "config.json")), debug_level=1, quiet=True)
settings = {**(stub.config(f"ai/{AI_ENIGMA_19_PLUS}") or {}), "enigma19plus_opening_natural_loss": args.loss}
engine = KataGoEngine(stub, stub.config("engine"))
tab, times, games = collections.Counter(), [], 0
try:
    for g in json.load(open(os.path.join(args.recon, "summary.json"), encoding="utf-8")):
        games += 1
        for n in range(args.until - 1):
            node = load_sgf_to_move(os.path.join(args.recon, g["game"] + ".sgf"), n)
            if node.next_player != g["ai"] or not node.children:
                continue
            played = node.children[0].move.gtp()
            root = node
            while root.parent:
                root = root.parent
            game = DebugGame(katrain=stub, engine=engine, move_tree=root)
            game.set_current_node(node)
            stub.game = game
            node.analyze(engine)
            while not node.analysis_complete:
                time.sleep(0.02)
                engine.check_alive(exception_if_dead=True)
            top = node.candidate_moves[0]["move"]
            tab["turns"] += 1
            if played != top:
                continue
            tab["best played"] += 1
            del stub.logs[:]
            strat = STRATEGY_REGISTRY[AI_ENIGMA_19_PLUS](game, settings)
            t0 = time.time()
            out = strat._opening_natural_move(Move.from_gtp(top, player=node.next_player), node.next_player)
            times.append(time.time() - t0)
            msg = next((str(m) for m, _ in stub.logs if "Natural:" in str(m)), "")
            tab["swapped" if out else "forced" if "near-forced" in msg else "no natural move"] += 1
            print(f"{g['game']} m{n + 1} {top}: {re.sub(r'^.*?Natural: ', '', msg)[:170]}", flush=True)
finally:
    engine.shutdown(finish=False)
print(f"games {games} " + " ".join(f"| {k} {v} ({v / games:.2f}/game)" for k, v in tab.items()))
print("extra time mean %.2f max %.2f s" % (sum(times) / max(1, len(times)), max(times, default=0)))
