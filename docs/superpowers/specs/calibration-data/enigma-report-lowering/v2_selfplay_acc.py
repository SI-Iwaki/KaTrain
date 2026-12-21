"""自己対局の保存 SGF（KT 解析つき）から、本物の game_report の AI 側の一致率と正確度（accuracy）を出す（KataGo 不要）。

ハーネスの games.jsonl は top1 / top5 / mean_ptloss しか残さないので、正確度はここで SGF から出し直す。
WATCH 木（末尾のパスを除く）・全体。games.jsonl の own_top1 と一致することを検算として出す。
使い方: python v2_selfplay_acc.py experiments/selfplay/<dir> [...]   標準出力は ASCII のみ。
"""
import glob
import json
import os
import statistics as st
import sys

os.environ["KIVY_NO_ARGS"] = "1"
sys.path.insert(0, os.getcwd())
from katrain.core.ai import game_report  # noqa: E402
from katrain.core.game import Game, KaTrainSGF  # noqa: E402
from katrain_debug import selfplay_stats as S  # noqa: E402
from katrain_debug.katrain_stub import KaTrainStub  # noqa: E402


class _NoEngine:
    def request_analysis(self, *a, **k):
        return None

    def terminate_queries(self, *a, **k):
        return None

    def check_alive(self, *a, **k):
        return True

    def is_idle(self):
        return True


stub = KaTrainStub(os.path.expanduser("~/.katrain/config.json"), debug_level=0, quiet=True)
thr = stub.config("trainer/eval_thresholds")
for d in sys.argv[1:]:
    games = {(g["arm"], g["seed"]): g for g in map(json.loads, open(os.path.join(d, "games.jsonl"), encoding="utf-8"))}
    out = {}
    for (arm, seed), g in sorted(games.items()):
        hits = glob.glob(os.path.join(d, "sgf", f"{arm}_{seed}_*.sgf"))
        if not hits:
            continue
        root = KaTrainSGF.parse_file(hits[0])
        node = root
        while True:  # 解析は KT から読む（GUI で開いたのと同じ・エンジンは要らない）
            if node.analysis_from_sgf:
                node.load_analysis()
            if not node.children:
                break
            node = node.children[0]
        game = Game(stub, {"B": _NoEngine(), "W": _NoEngine()}, move_tree=root, analyze_fast=False)
        stub.game = game
        with S.watch_prune(game):
            stats, _, ptloss = game_report(game, thr)
        c = g["ai_color"]
        s = stats.get(c) or {}
        out[(arm, seed)] = (s.get("ai_top_move"), s.get("accuracy"), g["own_top1"])
    for arm in sorted({k[0] for k in out}):
        v = [out[k] for k in out if k[0] == arm]
        bad = sum(abs((a or 0) - (b or 0)) > 1e-9 for a, _x, b in v)
        print(f"{d} {arm}: n={len(v)} top1 {100 * st.mean(x[0] for x in v):.1f}% acc {st.mean(x[1] for x in v):.1f}"
              f" (check vs games.jsonl own_top1: {bad} mismatches)")
    json.dump({f"{a}_{s}": v for (a, s), v in out.items()}, open(os.path.join(d, "v2_acc.json"), "w"))
