"""難解＋13/19路の「終局レポート引き下げ」（target_accuracy / surplus_trap_max_loss / forced_hp_guard）を、打たれた棋譜の同じ局面で比べる。

    PYTHONPATH=. python report_lowering_stock.py --size 19 --out OUT.json SGF:COLOR [SGF:COLOR ...]   # KataGo 起動あり
    PYTHONPATH=. python report_lowering_stock.py --size 13 --out OUT.json --set enigma13plus_underdog_until_move=50 -- SGF:COLOR ...  # 全腕の設定を上書き
    python report_lowering_stock.py --report OUT.json                                                # 保存した結果の簡易集計
    python report_lowering_agg.py 19 OUT.json [...]                                                  # 本集計（局ごとの差と区間）

棋譜は ../enigma-opening-deficit/extend_logs_to_sgf.py で実戦ログから作る。COLOR は AI の色。
AI の全手番で 4 腕（off / off2＝off の走らせ直し / lite＝guard だけ 0.9 にして target と surplus は OFF＝それでも約 8 つの変更の束は全部 ON / on＝ユーザー設定）を同じ乱数の種で走らせ、
選んだ手と最善手を同じ子局面の検証（損・相手の期待損失 E・応手の見つけやすさ find・9段 hp）で測る。
局面は棋譜のまま＝手が変わった後の展開と勝敗は入らない。実戦中の KaTrain と同時に走らせないこと。標準出力は ASCII のみ。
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
KINDS = (
    ("Report fallback: played", "fallback"),
    ("Terminal swap: played", "terminal"),
    ("Deficit swap: played", "swap"),
    ("Deficit: played", "deficit"),
    ("Natural: played", "natural"),
    ("Deviate: played", "trap"),
    ("Gamble: played", "trap"),
    ("Underdog: played", "underdog"),
    ("Overdraft: played", "trap"),
    ("Near: played", "near"),
)
SURPLUS = {13: 8.0, 19: 12.0}


def arm_settings(size, on_arm=None):
    """4 腕の (target_accuracy, surplus_trap_max_loss, forced_hp_guard)。on_arm を渡すと on をその値にし、lite の guard も揃える（第3世代 Task C）。"""
    k = f"enigma{size}plus_"
    keys = (k + "target_accuracy", k + "surplus_trap_max_loss", k + "forced_hp_guard")
    on = tuple(on_arm) if on_arm else (50, SURPLUS[size], 0.9)
    off, lite = (0, 0.0, 0.7), (0, 0.0, on[2])
    return {a: dict(zip(keys, v)) for a, v in (("off", off), ("off2", off), ("lite", lite), ("on", on))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("games", nargs="*")
    ap.add_argument("--out")
    ap.add_argument("--size", type=int, default=19, choices=(13, 19))
    ap.add_argument("--report")
    ap.add_argument("--set", nargs="*", default=[], help="key=val をローカル設定に上書き（全腕共通）")
    ap.add_argument("--on", help="on 腕の target_accuracy,surplus_trap_max_loss,forced_hp_guard（既定 50,SURPLUS,0.9・lite の guard も揃う）")
    a = ap.parse_args()
    if a.report:
        return report(json.load(open(a.report, encoding="utf-8")))
    import numpy as np
    import katrain.core.ai as ai
    from katrain.core.ai import (
        STRATEGY_REGISTRY,
        enigma9_expected_punish,
        enigma9_hp_lookup,
        enigma9_reply_findability,
        enigma9_reply_table,
        enigma9_verified_metrics,
        enigma_live_report,
        game_report,
    )
    from katrain.core.constants import ADDITIONAL_MOVE_ORDER, AI_ENIGMA_13_PLUS, AI_ENIGMA_19_PLUS, DATA_FOLDER
    from katrain.core.engine import KataGoEngine
    from katrain_debug.katrain_stub import KaTrainStub
    from katrain_debug.runner import DebugGame, load_sgf_to_move

    print("ai.py:", ai.__file__, flush=True)
    strategy = {13: AI_ENIGMA_13_PLUS, 19: AI_ENIGMA_19_PLUS}[a.size]
    stub = KaTrainStub(os.path.expanduser(os.path.join(DATA_FOLDER, "config.json")), debug_level=1, quiet=True)
    base = dict(stub.config(f"ai/{strategy}"))
    for kv in a.set:
        k, v = kv.split("=", 1)
        try:
            v = float(v) if "." in v else int(v)
        except ValueError:
            pass
        base[k] = v
    print("override:", {kv.split("=")[0]: base[kv.split("=")[0]] for kv in a.set}, flush=True)
    on_arm = None
    if a.on:
        ta, sp, gd = a.on.split(",")
        on_arm = (int(ta), float(sp), float(gd))
    arms = {k: {**base, **v} for k, v in arm_settings(a.size, on_arm).items()}
    for k, v in arms.items():
        print(f"arm {k}: " + ", ".join(f"{kk}={vv}" for kk, vv in sorted(v.items()) if any(
            t in kk for t in ("target_accuracy", "surplus", "guard", "max_loss", "close_cost", "near_margin", "natural", "underdog",
                              "deficit"))), flush=True)
    thresholds = stub.config("trainer/eval_thresholds")
    engine = KataGoEngine(stub, stub.config("engine"))
    data = {"rows": [], "reports": {}}
    r3 = lambda d: {k: round(v, 3) if isinstance(v, float) else v for k, v in d.items()}

    def wait(nodes, limit=600):
        """False when some node can never complete (engine idle but analysis missing) or on timeout."""
        t, idle, retried = time.time(), 0, False
        while True:
            left = [n for n in nodes if not n.analysis_complete]
            if not left:
                return True
            time.sleep(0.05)
            engine.check_alive(exception_if_dead=True)
            idle = idle + 1 if not engine.queries and engine.write_queue.empty() else 0
            if idle > 60 or time.time() - t > limit:
                print(f"incomplete nodes {[n.depth for n in left][:10]} (of {len(left)}), queries pending {len(engine.queries)}", flush=True)
                print([str(m)[:200] for m, _l in stub.logs if "rror" in str(m) or "llegal" in str(m)][:4], flush=True)
                if retried:
                    return False
                retried, idle, t = True, 0, time.time()
                for n in left:
                    n.analyze(engine)

    try:
        for spec in a.games:
            path, color = spec.rsplit(":", 1)
            name, t0 = os.path.basename(path)[:-4], time.time()
            node = load_sgf_to_move(path, 0)
            game = DebugGame(katrain=stub, engine=engine, move_tree=node)
            stub.game, sign, opp = game, (1 if color == "B" else -1), ("W" if color == "B" else "B")
            line, walk = [node], node
            while walk.children:
                walk = walk.children[0]
                line.append(walk)
            for n in line:
                n.analyze(engine)
            if not wait(line):  # a restored game can end with a move KataGo calls illegal: drop the tail
                bad = next(k for k, n in enumerate(line) if not n.analysis_complete)
                print(f"{name}: cut at move {bad} of {len(line) - 1}", flush=True)
                if bad < len(line) - 3:
                    continue
                line = line[:bad]
                line[-1].children = []
            game.set_current_node(line[-1])
            data["reports"][name] = {
                "color": color,
                "moves": len(line) - 1,
                "stats": game_report(game, thresholds)[0],
                "final_lead": line[-1].analysis["root"]["scoreLead"] * sign,
            }
            for node in line[:-1]:
                if node.next_player != color:
                    continue
                game.set_current_node(node)
                cands = node.candidate_moves
                fc = [d for d in cands if d["order"] < ADDITIONAL_MOVE_ORDER and "prior" in d]
                cx = min(
                    1.0, sum(max(d["pointsLost"], 0) * d["prior"] for d in fc) / (sum(d["prior"] for d in fc) or 1e-6)
                )
                live = enigma_live_report(node.nodes_from_root, color)
                rec = {
                    "game": name,
                    "depth": node.depth,
                    "lead": round(node.analysis["root"]["scoreLead"] * sign, 2),
                    "cx": round(cx, 4),
                    "best": cands[0]["move"],
                    "actual": node.children[0].move.gtp(),
                    "live_acc": live and round(live["accuracy"], 1),
                    "arms": {},
                }
                for arm, settings in arms.items():
                    del stub.logs[:]
                    random.seed(node.depth)
                    np.random.seed(node.depth)
                    s, t = STRATEGY_REGISTRY[strategy](game, settings), time.time()
                    move, _ = s.generate_move()
                    text = "\n".join(str(m) for m, _l in stub.logs)
                    rec["arms"][arm] = {
                        "move": move.gtp(),
                        "kind": next((k for m, k in KINDS if m in text), "other"),
                        "t": round(time.time() - t, 2),
                        "active": s._report_lowering_active(),
                        "surplus": text.count("] Surplus: lead="),
                        "reserve_sp": text.count("surplus probe"),
                    }
                rec["yose"] = bool(getattr(game, f"_enigma{a.size}plus_endgame", False))
                moves = [
                    g for g in dict.fromkeys([rec["best"]] + [x["move"] for x in rec["arms"].values()]) if g != "pass"
                ]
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
                    rec["met"][g] = r3(
                        {
                            "lead": lead,
                            "loss": None if best_lead is None else best_lead - lead,
                            "e": enigma9_expected_punish(table, reply_hp)[0],
                            "find": enigma9_reply_findability(table, reply_hp),
                            "hp": own(g),
                        }
                    )
                data["rows"].append(rec)
            json.dump(data, open(a.out, "w", encoding="utf-8"))
            print(f"{name} {color}: {len(line) - 1} moves, {time.time() - t0:.0f}s", flush=True)
    finally:
        engine.shutdown(finish=False)
    report(data)


def report(data):
    rows, games = data["rows"], collections.defaultdict(list)
    for r in rows:
        games[r["game"]].append(r)
    print("== game_report of the games as played (AI side / opponent)")
    for g, x in data["reports"].items():
        c = x["color"]
        o = "W" if c == "B" else "B"
        p = (
            lambda s: f"top1 {s['ai_top_move']:.1%} top5 {s['ai_top5_move']:.1%} acc {s['accuracy']:.1f} wt {s['weighted_ptloss']:.2f} mean {s['mean_ptloss']:.2f}"
        )
        print(
            f"  {g} {c} moves {x['moves']:3d} final lead {x['final_lead']:+.0f} | {p(x['stats'][c])} | opp {p(x['stats'][o])}"
        )
    arms = list(rows[0]["arms"])
    met = lambda r, arm: r["met"].get(r["arms"][arm]["move"]) or {}
    best = lambda r, arm: r["arms"][arm]["move"] == r["best"]

    def acc(sel, arm):
        num = den = 0
        for r in sel:
            loss = max(0, met(r, arm).get("loss") or 0)
            w = max(0.05, min(1.0, max(r["cx"], loss / 4)))
            num, den = num + loss * w, den + w
        return 100 * 0.75 ** (num / (den or 1e-6))

    def block(label, sel):
        print(f"== {label}: {len(sel)} turns")
        if not sel:
            return
        for arm in arms:
            z = [met(r, arm) for r in sel if not best(r, arm) and met(r, arm)]
            paid = [max(0, m["loss"]) for m in z]
            ge2 = sum(m["e"] >= 2 for m in z)
            print(
                f"  {arm:5s} best {sum(best(r, arm) for r in sel) / len(sel):.1%} | acc {acc(sel, arm):.1f} | off-best n {len(z)} loss {st.mean(paid or [0]):.2f} E {st.mean([m['e'] for m in z] or [0]):.2f} "
                f"find {st.mean([m['find'] for m in z] or [0]):.2f} hp {st.mean([m['hp'] for m in z] or [0]):.2f} E>=2 {ge2} easy(find>=.5) {sum(m['find'] >= .5 for m in z)} | "
                f"E all {st.mean([met(r, arm).get('e', 0) for r in sel]):.2f} | t med {st.median([r['arms'][arm]['t'] for r in sel]):.2f} p95 {sorted(r['arms'][arm]['t'] for r in sel)[int(len(sel) * .95)]:.2f} | {dict(collections.Counter(r['arms'][arm]['kind'] for r in sel))}"
            )

    block("all", rows)
    block("depth < 110", [r for r in rows if r["depth"] < 110])
    block("depth >= 110", [r for r in rows if r["depth"] >= 110])
    block("lead < 10", [r for r in rows if r["lead"] < 10])
    block("10 <= lead < 50", [r for r in rows if 10 <= r["lead"] < 50])
    block("lead >= 50", [r for r in rows if r["lead"] >= 50])
    for arm in arms[1:]:
        d = [(sum(best(r, arm) for r in rs) - sum(best(r, "off") for r in rs)) / len(rs) for rs in games.values()]
        random.seed(1)
        b = sorted(st.mean(random.choices(d, k=len(d))) for _ in range(10000))
        print(
            f"{arm}-off per-game top1 diff mean {st.mean(d):+.3f} [{b[250]:+.3f},{b[9750]:+.3f}] {[round(x, 3) for x in d]}"
        )
    for arm in ("lite", "on"):
        print(f"-- off -> {arm}")
        for label, sel in (
            ("best -> other", [r for r in rows if best(r, "off") and not best(r, arm)]),
            ("other -> best", [r for r in rows if not best(r, "off") and best(r, arm)]),
            (
                "other -> other'",
                [
                    r
                    for r in rows
                    if not best(r, "off") and not best(r, arm) and r["arms"]["off"]["move"] != r["arms"][arm]["move"]
                ],
            ),
        ):
            ps = [(met(r, "off"), met(r, arm)) for r in sel if met(r, "off") and met(r, arm)]
            if ps:
                print(
                    f"  {label} n={len(ps)}: "
                    + " | ".join(
                        f"{k} {st.mean(max(0, p[0][k]) for p in ps):.2f}->{st.mean(max(0, p[1][k]) for p in ps):.2f}"
                        for k in ("loss", "e", "find", "hp")
                    )
                    + f" | E ratio<0.7: {sum(p[1]['e'] < .7 * p[0]['e'] for p in ps)} | {dict(collections.Counter(r['arms'][arm]['kind'] for r in sel))}"
                )
    fb = [r for r in rows if r["arms"]["on"]["kind"] == "fallback" and met(r, "on") and r["best"] in r["met"]]
    if fb:
        B = [r["met"][r["best"]] for r in fb]
        P = [met(r, "on") for r in fb]
        print(
            f"-- fallback (on) n={len(fb)}: lead med {st.median(r['lead'] for r in fb):+.0f} | loss {st.mean(p['loss'] for p in P):.2f} max {max(p['loss'] for p in P):.1f} | E best {st.mean(b['e'] for b in B):.2f} -> {st.mean(p['e'] for p in P):.2f} | "
            f"find {st.mean(b['find'] for b in B):.2f} -> {st.mean(p['find'] for p in P):.2f} | E<0.7 best {sum(p['e'] < .7 * b['e'] for p, b in zip(P, B))}"
        )


if __name__ == "__main__":
    sys.exit(main())
