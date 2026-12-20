"""「最善手の差し替え」（spec §8）で、その後の罠と一致率がどう変わるかを、同じ局面の 2 分岐で比べる（KataGo 起動あり）。

    PYTHONPATH=. python deficit_swap_branch.py --out OUT.json --sgf-dirs DIR[,DIR] STOCK.json [STOCK.json ...]
    python deficit_swap_branch.py --report OUT.json

STOCK.json は deficit_swap_stock.py か deficit_swap_from_logs.py の出力。差し替えが働く手番をすべて（選別なし）使い、最善手と差し替えた手のそれぞれから
「相手の KataGo 最善応手 → 今の本体」を 4 手番つづける。打った手の E（相手の損の見込み）は、どの経路の手も同じ子局面の検証で測る。
両方の分岐とも差し替えは ON。13路は --size 13（STOCK を作ったときと同じ --set KEY=VAL を付ける。KEY は接頭辞なし）。実戦中の KaTrain と同時に走らせないこと。標準出力は ASCII のみ。
"""

import argparse
import json
import math
import os
import statistics as st
import time

os.environ["KIVY_NO_ARGS"] = "1"
HORIZON = 4


def ci(ds):
    m = st.mean(ds)
    half = 1.96 * st.stdev(ds) / math.sqrt(len(ds)) if len(ds) > 1 else float("nan")
    return f"{m:+.2f} [{m - half:+.2f},{m + half:+.2f}]"


def report(rows):
    for name, rs in (("all", rows), ("free", [r for r in rows if r["vloss"] < 0.3]), ("big trap", [r for r in rows if r["vloss"] >= 0.3])):
        if not rs:
            continue
        print(f"\n{name}: {len(rs)} positions / {len({r['game'] for r in rs})} games. swap: loss {st.mean(r['vloss'] for r in rs):+.2f}, "
              f"E {st.mean(r['e'] for r in rs):.2f} vs best {st.mean(r['best_e'] for r in rs):.2f}")
        h = HORIZON
        rs = [r for r in rs if min(len(r["best_turns"]), len(r["swap_turns"])) == h]
        for label, f in (
            ("best moves played", lambda t: t["match"]),
            ("sum of E", lambda t: t["e"]),
            ("moves with E>=1", lambda t: t["e"] >= 1),
            ("moves with E>=2", lambda t: t["e"] >= 2),
        ):
            b, n = [[float(sum(f(t) for t in r[k][:h])) for r in rs] for k in ("best_turns", "swap_turns")]
            print(f"  next {h} turns {label:18s} best {st.mean(b):5.2f} swap {st.mean(n):5.2f} diff {ci([y - x for x, y in zip(b, n)])}")
        d = [r["swap_turns"][-1]["lead"] - r["best_turns"][-1]["lead"] for r in rs]
        print(f"  lead after {h} turns (n={len(d)}): diff {ci(d)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stock", nargs="*")
    ap.add_argument("--sgf-dirs", default="")
    ap.add_argument("--out")
    ap.add_argument("--report")
    ap.add_argument("--size", type=int, default=19)
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VAL")
    a = ap.parse_args()
    if a.report:
        return report(json.load(open(a.report, encoding="utf-8")))
    from katrain.core.ai import (STRATEGY_REGISTRY, enigma9_expected_punish, enigma9_hp_lookup, enigma9_reply_findability,
                                 enigma9_reply_table, enigma_deficit_swap_pick)
    from katrain.core.constants import AI_ENIGMA_13_PLUS, AI_ENIGMA_19_PLUS, DATA_FOLDER
    from katrain.core.engine import KataGoEngine
    from katrain.core.sgf_parser import Move
    from katrain_debug.katrain_stub import KaTrainStub
    from katrain_debug.runner import DebugGame, load_sgf_to_move

    strategy = {13: AI_ENIGMA_13_PLUS, 19: AI_ENIGMA_19_PLUS}[a.size]
    max_loss, pos = STRATEGY_REGISTRY[strategy].DEFICIT_MAX_LOSS, []
    for f in a.stock:
        for r in json.load(open(f, encoding="utf-8")):
            # 差し替えは「結局最善手を打つ出口」でだけ働く（9段委譲・9段のほぼ必ず打つ手は対象外）
            if not r["entries"] or r["forced"] or not (r["kind"] == "swap" or (r["move"] == r["best"] and r["kind"] in ("best", "other"))):
                continue
            c = enigma_deficit_swap_pick(r["entries"], r["best"], max_loss)
            if c:
                pos.append({"game": r["game"], "depth": r["depth"], "lead": r["lead"], "best": r["best"], "swap": c["gtp"], "vloss": c["loss"],
                            "e": c["e"], "find": c["find"], "hp": c["own_hp"], "best_e": r["entries"][0]["e"], "best_hp": r["entries"][0]["own_hp"]})
    print(f"positions: {len(pos)}")
    stub = KaTrainStub(os.path.expanduser(os.path.join(DATA_FOLDER, "config.json")), debug_level=1, quiet=True)
    settings = dict(stub.config(f"ai/{strategy}") or {})
    settings.update({f"enigma{a.size}plus_{k}": float(v) for k, v in (x.split("=") for x in a.set)})
    engine, rows = KataGoEngine(stub, stub.config("engine")), []

    def wait(node):
        node.analyze(engine)
        t = time.time()
        while not node.analysis_complete:
            time.sleep(0.01)
            engine.check_alive(exception_if_dead=True)
            if time.time() - t > 120:
                raise SystemExit("analysis timeout")

    try:
        for i, p in enumerate(pos):
            path = next(q for q in (os.path.join(d, p["game"] + ".sgf") for d in a.sgf_dirs.split(",")) if os.path.exists(q))
            node = load_sgf_to_move(path, p["depth"])
            root = node
            while root.parent:
                root = root.parent
            rec = dict(p)
            for label in ("best", "swap"):
                game = DebugGame(katrain=stub, engine=engine, move_tree=root)
                game.set_current_node(node)
                stub.game = game
                me = node.next_player
                cur, turns = game.play(Move.from_gtp(p[label], player=me)), []
                for _ in range(HORIZON):
                    wait(cur)
                    reply = cur.candidate_moves[0]["move"]
                    nxt = game.play(Move.from_gtp(reply, player=cur.next_player))
                    wait(nxt)
                    s = STRATEGY_REGISTRY[strategy](game, settings)
                    move, _ = s.generate_move()
                    if move.is_pass or reply == "pass":
                        break
                    probe = s._probe_children([move.gtp()], me)[0][move.gtp()]
                    table, _b = enigma9_reply_table(probe["clean"]["moveInfos"], "W" if me == "B" else "B")
                    reply_hp = enigma9_hp_lookup(probe["hp"]["humanPolicy"], game.board_size)
                    turns.append({"move": move.gtp(), "match": move.gtp() == nxt.candidate_moves[0]["move"], "e": enigma9_expected_punish(table, reply_hp)[0],
                                  "find": enigma9_reply_findability(table, reply_hp), "lead": (1 if me == "B" else -1) * nxt.analysis["root"]["scoreLead"]})
                    cur = game.play(move)
                rec[label + "_turns"] = turns
            rows.append(rec)
            json.dump(rows, open(a.out, "w", encoding="utf-8"), indent=1)
            seq = lambda ts: " ".join(("=" if t["match"] else "") + f"{t['e']:.1f}" for t in ts)
            print(f"[{i + 1}/{len(pos)}] {p['game']} d{p['depth']} lead {p['lead']:+.0f} {p['best']} hp {p['best_hp']:.2f} E {p['best_e']:.1f} -> {p['swap']} hp {p['hp']:.2f} "
                  f"loss {p['vloss']:+.1f} E {p['e']:.1f} | best: {seq(rec['best_turns'])} | swap: {seq(rec['swap_turns'])}", flush=True)
    finally:
        engine.shutdown(finish=False)
    report(rows)


if __name__ == "__main__":
    main()
