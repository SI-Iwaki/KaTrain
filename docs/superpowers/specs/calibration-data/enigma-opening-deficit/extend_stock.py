"""「序盤の劣勢」の窓が終わった後も、大きくリードしている間は続ける案（spec §10・未実装）を、打たれた棋譜の同じ局面で数える。

    PYTHONPATH=. python extend_stock.py --size 19 --out OUT.json SGF:COLOR [SGF:COLOR ...]     # KataGo 起動あり。棋譜は extend_logs_to_sgf.py で作る
    python extend_stock.py --size 19 --report OUT.json                                        # 保存した結果の集計（KataGo 不要）

窓の後（19路 110 手目・13路 50 手目から）の AI の全手番で、現状（窓は設定どおり）を 2 回（now / repeat＝探索の揺れの物差し）と、窓を終局まで
延ばした版（ext）を 1 回走らせ、選んだ手を同じ子局面の検証で測る。リードの条件は集計のときに掛ける。局面は棋譜のまま＝手が変わった後の展開は
入らない。ヨセの判定（sticky）は先に走る now の版が立てる。実戦中の KaTrain と同時に走らせないこと。標準出力は ASCII のみ。
"""

import argparse
import collections
import json
import os
import random
import statistics as st
import sys
import time

os.environ["KIVY_NO_ARGS"] = "1"
WINDOW = {19: 110, 13: 50}
KINDS = (("Deficit swap: played", "swap"), ("Deficit: played", "deficit"), ("Natural: played", "natural"), ("Deviate: played", "trap"),
         ("Gamble: played", "trap"), ("Underdog: played", "trap"), ("Overdraft: played", "trap"), ("Near: played", "near"))


def report(rows, size):
    games = collections.defaultdict(list)
    for r in rows:
        games[r["game"]].append(r)
    n_games, n_turns = len(games), sum(rs[0]["ai_turns"] for rs in games.values())
    best = lambda r, arm: r["arms"][arm]["move"] == r["best"]
    met = lambda r, arm: r["met"].get(r["arms"][arm]["move"]) or {}
    kind = lambda r, arm: "best" if best(r, arm) else r["arms"][arm]["kind"]
    print(f"{n_games} games, {n_turns} AI moves in total, {len(rows)} of them after move {WINDOW[size]}")

    def line(label, sel):
        a, b = sum(best(r, "now") for r in sel), sum(best(r, "ext") for r in sel)
        loss, e = ({arm: sum(max(0, met(r, arm).get(k) or 0) for r in sel) / n_games for arm in ("now", "ext")} for k in ("loss", "e"))
        left = [met(r, "ext")["lead"] for r in sel if kind(r, "ext") in ("deficit", "swap") and met(r, "ext")]
        print(f"  {label:28s} turns {len(sel):4d} | best {a}->{b} ({(b - a) / n_games:+.2f}/game, {(b - a) / n_turns:+.1%} of all moves) | loss/game "
              f"{loss['now']:.1f}->{loss['ext']:.1f} | E/game {e['now']:.1f}->{e['ext']:.1f} | min lead left {min(left, default=0):+.1f}")

    for th in {19: (10, 15, 20, 25, 30, 40), 13: (8, 10, 12, 15, 20)}[size]:
        each = [r for r in rows if r["lead"] >= th]
        latched = []
        for rs in games.values():
            for r in rs:
                if r["lead"] < th:
                    break
                latched.append(r)
        line(f"lead>={th} every move", each)
        line(f"lead>={th} every move, no yose", [r for r in each if not r["yose"]])
        line(f"lead>={th} checked once ({len({r['game'] for r in latched})} games)", latched)
    th = {19: 20, 13: 10}[size]
    z = [r for r in rows if r["lead"] >= th]
    diff = [sum(best(r, "ext") - best(r, "now") for r in rs if r["lead"] >= th) for rs in games.values()]
    random.seed(1)
    boot = sorted(st.mean(random.choices(diff, k=len(diff))) for _ in range(10000))
    print(f"\nlead>={th} every move: per-game change of best moves {diff}, mean {st.mean(diff):+.2f} [{boot[250]:+.2f},{boot[9750]:+.2f}]; "
          f"now vs repeat: best {sum(best(r, 'now') for r in z)} vs {sum(best(r, 'repeat') for r in z)}, different move {sum(r['arms']['now']['move'] != r['arms']['repeat']['move'] for r in z)}")
    print("  now -> ext:", dict(collections.Counter((kind(r, "now"), "same" if r["arms"]["now"]["move"] == r["arms"]["ext"]["move"] else kind(r, "ext")) for r in z).most_common()))
    for label, sel in (("best -> other", [r for r in z if best(r, "now") and not best(r, "ext")]),
                       ("trap/natural -> other", [r for r in z if not best(r, "now") and r["arms"]["now"]["move"] != r["arms"]["ext"]["move"]])):
        ps = [(met(r, "now"), met(r, "ext")) for r in sel if met(r, "now") and met(r, "ext")]
        if ps:
            print(f"  {label} (n={len(ps)}): " + " | ".join(f"{k} {st.mean(p[0][k] for p in ps):.2f}->{st.mean(p[1][k] for p in ps):.2f}" for k in ("loss", "e", "find", "hp"))
                  + f" | E>=2: {sum(p[0]['e'] >= 2 for p in ps)}->{sum(p[1]['e'] >= 2 for p in ps)}")
    paid = [met(r, "ext")["loss"] for r in z if kind(r, "ext") == "deficit" and met(r, "ext")]
    print(f"  deficit moves {len(paid) / n_games:.1f}/game, loss mean {st.mean(paid):.1f} median {st.median(paid):.1f} max {max(paid):.1f}, >=10: {sum(x >= 10 for x in paid)}")
    still = [r["met"][r["best"]]["hp"] for r in z if best(r, "ext") and r["best"] in r["met"]]
    print("  still the best move, by its 9d policy: " + " ".join(f"{lo:.0%}-{hi:.0%}:{sum(lo <= h < hi for h in still)}" for lo, hi in ((0, .5), (.5, .7), (.7, .85), (.85, .95), (.95, 1.01))))
    for g, rs in games.items():
        s = [r for r in rs if r["lead"] >= th]
        print(f"  {g}: lead {rs[0]['lead']:+.0f} at the start, {min(r['lead'] for r in rs):+.0f}..{max(r['lead'] for r in rs):+.0f} after; turns {len(s)}, best "
              f"{sum(best(r, 'now') for r in s)}->{sum(best(r, 'ext') for r in s)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("games", nargs="*")
    ap.add_argument("--size", type=int, default=19, choices=(13, 19))
    ap.add_argument("--out")
    ap.add_argument("--report")
    ap.add_argument("--stop", type=int, default=999)
    a = ap.parse_args()
    if a.report:
        return report(json.load(open(a.report, encoding="utf-8")), a.size)
    from katrain.core.ai import (STRATEGY_REGISTRY, enigma9_expected_punish, enigma9_hp_lookup, enigma9_reply_findability,
                                 enigma9_reply_table, enigma9_verified_metrics)
    from katrain.core.constants import AI_ENIGMA_13_PLUS, AI_ENIGMA_19_PLUS, DATA_FOLDER
    from katrain.core.engine import KataGoEngine
    from katrain_debug.katrain_stub import KaTrainStub
    from katrain_debug.runner import DebugGame, load_sgf_to_move

    strategy, prefix = {13: AI_ENIGMA_13_PLUS, 19: AI_ENIGMA_19_PLUS}[a.size], f"enigma{a.size}plus"
    stub = KaTrainStub(os.path.expanduser(os.path.join(DATA_FOLDER, "config.json")), debug_level=1, quiet=True)
    base, key = dict(stub.config(f"ai/{strategy}")), f"{prefix}_opening_deficit_until_move"
    arms = {"now": {**base, key: WINDOW[a.size]}, "repeat": {**base, key: WINDOW[a.size]}, "ext": {**base, key: 9999}}
    engine, rows = KataGoEngine(stub, stub.config("engine")), []
    r3 = lambda d: {k: round(v, 3) if isinstance(v, float) else v for k, v in d.items()}
    try:
        for spec in a.games:
            path, color = spec.rsplit(":", 1)
            node = load_sgf_to_move(path, 0)
            game = DebugGame(katrain=stub, engine=engine, move_tree=node)
            stub.game, t0, n0 = game, time.time(), len(rows)
            sign, opp = (1, "W") if color == "B" else (-1, "B")
            mine, walk = 0, node
            while walk.children:
                mine, walk = mine + (walk.next_player == color), walk.children[0]
            while node.children and node.depth < a.stop:
                if node.depth >= WINDOW[a.size] and node.next_player == color:
                    game.set_current_node(node)
                    node.analyze(engine)
                    t = time.time()
                    while not node.analysis_complete:
                        time.sleep(0.01)
                        engine.check_alive(exception_if_dead=True)
                        if time.time() - t > 120:
                            raise SystemExit("analysis timeout")
                    rec = {"game": os.path.basename(path)[:-4], "ai_turns": mine, "depth": node.depth, "lead": round(node.analysis["root"]["scoreLead"] * sign, 2),
                           "best": node.candidate_moves[0]["move"], "actual": node.children[0].move.gtp(), "arms": {}}
                    for arm, settings in arms.items():
                        del stub.logs[:]
                        s = STRATEGY_REGISTRY[strategy](game, settings)
                        move, _ = s.generate_move()
                        text = "\n".join(str(m) for m, _l in stub.logs)
                        rec["arms"][arm] = {"move": move.gtp(), "kind": next((k for m, k in KINDS if m in text), "other")}
                    rec["entries"] = [r3(e) for e in s._deficit_entries]  # ext の版が子局面で検証した候補
                    rec["yose"] = bool(getattr(game, f"_{prefix}_endgame", False))
                    moves = [g for g in dict.fromkeys([rec["best"]] + [x["move"] for x in rec["arms"].values()]) if g != "pass"]
                    probes, hp = s._probe_children(moves, color, parent_hp=True)
                    own = enigma9_hp_lookup(hp["humanPolicy"], game.board_size)
                    rec["met"], best_lead = {}, None
                    for g in moves:
                        p = probes.get(g) or {}
                        lead, _wr = enigma9_verified_metrics(p.get("clean"), color)
                        if lead is None or not (p.get("hp") or {}).get("humanPolicy"):
                            continue
                        best_lead = lead if g == rec["best"] else best_lead
                        table, _b = enigma9_reply_table(p["clean"]["moveInfos"], opp)
                        reply_hp = enigma9_hp_lookup(p["hp"]["humanPolicy"], game.board_size)
                        rec["met"][g] = r3({"lead": lead, "loss": None if best_lead is None else best_lead - lead, "e": enigma9_expected_punish(table, reply_hp)[0],
                                            "find": enigma9_reply_findability(table, reply_hp), "hp": own(g)})
                    rows.append(rec)
                node = node.children[0]
            json.dump(rows, open(a.out, "w", encoding="utf-8"))
            print(f"{os.path.basename(path)} {color}: {len(rows) - n0} turns, {time.time() - t0:.0f}s", flush=True)
    finally:
        engine.shutdown(finish=False)
    report(rows, a.size)


if __name__ == "__main__":
    sys.exit(main())
