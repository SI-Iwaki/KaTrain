"""natural_frontier_19.py の段位違い版: 9段だけでなく 5段・3段・1段・1級が打つ手も候補に入れ、段位ごとの humanPolicy を残す（KataGo 起動あり）。

使い方: PYTHONIOENCODING=utf-8 PYTHONPATH=. python <このファイル> <復元棋譜のディレクトリ>[,<もう1つ>] --out frontier.json [--until 60]
AI の手番すべてで、9段の humanPolicy が 2% 以上か、どれかの段位で 8% 以上の手（多い順に --max-cands 手）を読み、
検証済みの損・E・find_hp・着手後の勝率を残す。実戦のログの Score 行は使わない（プローブが hp 1% 未満の手に偏っているため）。
"""
import argparse
import json
import os
import time

os.environ["KIVY_NO_ARGS"] = "1"
ap = argparse.ArgumentParser()
ap.add_argument("recon")
ap.add_argument("--out", required=True)
ap.add_argument("--until", type=int, default=60)
ap.add_argument("--max-cands", type=int, default=24)
args = ap.parse_args()

from katrain.core.ai import (
    ENIGMA9_HP_CHILD_VISITS, STRATEGY_REGISTRY, enigma9_expected_punish, enigma9_hp_lookup,
    enigma9_reply_findability, enigma9_reply_table, enigma9_verified_metrics,
)
from katrain.core.constants import AI_ENIGMA_19_PLUS, DATA_FOLDER
from katrain.core.engine import KataGoEngine
from katrain.core.sgf_parser import Move
from katrain_debug.katrain_stub import KaTrainStub
from katrain_debug.runner import DebugGame, load_sgf_to_move

stub = KaTrainStub(os.path.expanduser(os.path.join(DATA_FOLDER, "config.json")), debug_level=0, quiet=True)
settings = stub.config(f"ai/{AI_ENIGMA_19_PLUS}") or {}
engine = KataGoEngine(stub, stub.config("engine"))
PROFS = ("rank_9d", "rank_5d", "rank_3d", "rank_1d", "rank_1k")
COLS = "ABCDEFGHJKLMNOPQRST"
ALL = [f"{c}{r}" for c in COLS for r in range(1, 20)]
out = []
try:
    for d in args.recon.split(","):
        for g in json.load(open(os.path.join(d, "summary.json"), encoding="utf-8")):
            sgf = os.path.join(d, g["game"] + ".sgf")
            root = load_sgf_to_move(sgf, 0)
            while root.parent:
                root = root.parent
            game = DebugGame(katrain=stub, engine=engine, move_tree=root)
            stub.game = game
            line, n = [], root
            while True:
                line.append(n)
                if not n.children or len(line) > args.until:
                    break
                n = n.children[0]
            for n in line:
                n.analyze(engine)
            while not all(n.analysis_complete for n in line):
                time.sleep(0.05)
                engine.check_alive(exception_if_dead=True)
            sign = 1 if g["ai"] == "B" else -1
            rec = {"game": g["game"], "ai": g["ai"], "floor": g["settings"].get("enigma19plus_min_own_hp", 0),
                   "leads": [sign * n.analysis["root"]["scoreLead"] for n in line], "turns": []}
            rec["wrs"] = [n.analysis["root"]["winrate"] if sign == 1 else 1 - n.analysis["root"]["winrate"] for n in line]
            rec["moves"] = [n.children[0].move.gtp() if n.children else None for n in line]
            for i, n in enumerate(line):
                if n.next_player != g["ai"] or not n.children:
                    continue
                game.set_current_node(n)
                strat = STRATEGY_REGISTRY[AI_ENIGMA_19_PLUS](game, settings)
                hp = {}
                for prof in PROFS:
                    a = strat._run_query(prof, include_policy=True, ownership=False, visits=ENIGMA9_HP_CHILD_VISITS,
                                         extra_settings={"humanSLProfile": prof, "ignorePreRootHistory": False})
                    hp[prof] = enigma9_hp_lookup(a["humanPolicy"], (19, 19))
                best = n.candidate_moves[0]["move"]
                played = rec["moves"][i]
                cands = [m for m in ALL if hp["rank_9d"](m) >= 0.02 or max(hp[p](m) for p in PROFS) >= 0.08]
                cands = sorted(cands, key=lambda m: -max(hp[p](m) for p in PROFS))[: args.max_cands]
                cands = list(dict.fromkeys([best, played] + cands))
                probes, _ = strat._probe_children(cands, g["ai"])
                blead, _ = enigma9_verified_metrics((probes.get(best) or {}).get("clean"), g["ai"])
                opp = "W" if g["ai"] == "B" else "B"
                rows = []
                for m in cands:
                    p = probes.get(m) or {}
                    lead, wr = enigma9_verified_metrics(p.get("clean"), g["ai"])
                    if lead is None or not p.get("hp") or "humanPolicy" not in p["hp"]:
                        continue
                    replies, _b = enigma9_reply_table(p["clean"]["moveInfos"], opp)
                    h = enigma9_hp_lookup(p["hp"]["humanPolicy"], (19, 19))
                    e, cov = enigma9_expected_punish(replies, h)
                    rows.append({"m": m, "hp": round(hp["rank_9d"](m), 4), **{p: round(hp[p](m), 4) for p in PROFS[1:]}, "loss": round(blead - lead, 2),
                                 "lead": round(lead, 2), "wr": round(wr, 3), "e": round(e, 2), "find": round(enigma9_reply_findability(replies, h), 3)})
                rec["turns"].append({"depth": i, "lead": round(rec["leads"][i], 2), "best": best, "played": played, "rows": rows})
            out.append(rec)
            json.dump(out, open(args.out, "w", encoding="utf-8"))
            print(g["game"], g["ai"], "floor", rec["floor"], "turns", len(rec["turns"]), "leads/5:", " ".join(f"{x:+.1f}" for x in rec["leads"][::5]), "min<=50 %.1f" % min(rec["leads"][:51]), flush=True)
finally:
    engine.shutdown(finish=False)
