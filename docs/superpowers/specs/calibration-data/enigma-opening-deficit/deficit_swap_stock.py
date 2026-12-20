"""「最善手の差し替え」（spec §8）の発動回数と、条件を変えたときの在庫を、打たれた棋譜の局面で直接数える（KataGo 起動あり）。

    PYTHONPATH=. python deficit_swap_stock.py --out FILE.json SGF:COLOR [SGF:COLOR ...]
    python deficit_swap_stock.py --report FILE.json        # 保存した結果の再集計（KataGo 不要）

13路は --size 13 --until 50 を付ける（--set KEY=VAL で難解＋の設定を上書き。KEY は接頭辞なし）。

窓（19路は 4〜109 手目）の AI の全手番で、今の本体（ユーザーの config のまま）を 1 回走らせ、子局面で検証した候補 `_deficit_entries` と
選んだ手を残す。局面は棋譜のまま＝差し替えた後の展開は入らない。実戦中の KaTrain と同時に走らせないこと。標準出力は ASCII のみ。
"""

import argparse
import collections
import json
import os
import re
import statistics as st
import sys
import time

os.environ["KIVY_NO_ARGS"] = "1"
KINDS = (("Deficit swap: played", "swap"), ("Deficit: played", "deficit"), ("Natural: played", "natural"), ("Deviate: played", "deviate"),
         ("Gamble: played", "trap"), ("Underdog: played", "trap"), ("Overdraft: played", "trap"), ("Near: played", "near"),
         ("Opening handoff", "handoff"), ("Best move wins", "best"))


def report(rows):
    games = len({r["game"] for r in rows})
    n = len(rows)
    match = [r for r in rows if r["move"] == r["best"]]
    swaps = [r for r in rows if r["kind"] == "swap"]
    print(f"{games} games, {n} window turns: best move {len(match)} ({len(match) / n:.1%}), without the swap {len(match) + len(swaps)} "
          f"({(len(match) + len(swaps)) / n:.1%}); swaps {len(swaps)} = {len(swaps) / games:.2f}/game")
    print("  kinds", dict(collections.Counter(r["kind"] for r in rows)), "| near-forced", sum(r["forced"] for r in rows), "of which best", sum(r["forced"] for r in match))
    hps = [r["best_hp"] for r in match if r["best_hp"] is not None]
    print("  best move played, by its 9d policy: " + " ".join(f"{lo:.0%}-{hi:.0%}:{sum(lo <= h < hi for h in hps)}" for lo, hi in ((0, .5), (.5, .7), (.7, .85), (.85, .95), (.95, 1.01))))
    for r in swaps:
        E = {c["gtp"]: c for c in r["entries"]}
        b, p = E[r["best"]], E[r["move"]]
        print(f"  swap {r['game']} d{r['depth']} lead {r['lead']:+.0f}: {r['best']} hp {b['own_hp']:.2f} E {b['e']:.1f} find {b['find']:.2f} -> "
              f"{r['move']} hp {p['own_hp']:.2f} loss {p['loss']:.1f} E {p['e']:.1f} find {p['find']:.2f}")
    if swaps:
        P = [next(c for c in r["entries"] if c["gtp"] == r["move"]) for r in swaps]
        B = [next(c for c in r["entries"] if c["gtp"] == r["best"]) for r in swaps]
        print("  mean over swaps: " + " | ".join(f"{k} {st.mean(c[k] for c in P):.2f} vs best {st.mean(c[k] for c in B):.2f}" for k in ("loss", "e", "find", "own_hp")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("games", nargs="*")
    ap.add_argument("--out")
    ap.add_argument("--report")
    ap.add_argument("--size", type=int, default=19)
    ap.add_argument("--until", type=int, default=110)
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VAL")
    a = ap.parse_args()
    if a.report:
        return report(json.load(open(a.report, encoding="utf-8")))
    from katrain.core.ai import STRATEGY_REGISTRY
    from katrain.core.constants import AI_ENIGMA_13_PLUS, AI_ENIGMA_19_PLUS, DATA_FOLDER
    from katrain.core.engine import KataGoEngine
    from katrain_debug.katrain_stub import KaTrainStub
    from katrain_debug.runner import DebugGame, load_sgf_to_move

    stub = KaTrainStub(os.path.expanduser(os.path.join(DATA_FOLDER, "config.json")), debug_level=1, quiet=True)
    strategy = {13: AI_ENIGMA_13_PLUS, 19: AI_ENIGMA_19_PLUS}[a.size]
    settings = dict(stub.config(f"ai/{strategy}") or {})
    settings.update({f"enigma{a.size}plus_{k}": float(v) for k, v in (x.split("=") for x in a.set)})
    print({k: v for k, v in settings.items() if "deficit" in k or "winning" in k})
    engine, rows = KataGoEngine(stub, stub.config("engine")), []
    try:
        for spec in a.games:
            path, color = spec.rsplit(":", 1)
            node = load_sgf_to_move(path, 0)
            root = node
            while root.parent:
                root = root.parent
            game = DebugGame(katrain=stub, engine=engine, move_tree=root)
            stub.game, t0, n0 = game, time.time(), len(rows)
            while node.children and node.depth < a.until:
                if node.depth >= 4 and node.next_player == color:
                    game.set_current_node(node)
                    node.analyze(engine)
                    t = time.time()
                    while not node.analysis_complete:
                        time.sleep(0.01)
                        engine.check_alive(exception_if_dead=True)
                        if time.time() - t > 120:
                            raise SystemExit("analysis timeout")
                    del stub.logs[:]
                    s = STRATEGY_REGISTRY[strategy](game, settings)
                    move, _ = s.generate_move()
                    text = "\n".join(str(m) for m, _l in stub.logs)
                    forced = re.search(r"Deficit: none \(\S+ is a near-forced 9d move, hp=(\d+)%", text)
                    ent = s._deficit_entries
                    rows.append({
                        "game": os.path.basename(path)[:-4], "depth": node.depth, "lead": node.analysis["root"]["scoreLead"] * (1 if color == "B" else -1),
                        "best": node.candidate_moves[0]["move"], "move": move.gtp(), "actual": node.children[0].move.gtp(),
                        "kind": next((k for m, k in KINDS if m in text), "other"), "forced": bool(forced),
                        "best_hp": int(forced[1]) / 100 if forced else ent[0]["own_hp"] if ent else None, "entries": ent,
                    })
                node = node.children[0]
            json.dump(rows, open(a.out, "w", encoding="utf-8"))
            print(f"{os.path.basename(path)} {color}: {len(rows) - n0} turns, {time.time() - t0:.0f}s", flush=True)
    finally:
        engine.shutdown(finish=False)
    report(rows)


if __name__ == "__main__":
    main()
