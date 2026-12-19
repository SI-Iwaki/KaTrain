"""中盤の「自然な手への差し替え」が直後の罠を減らすかを、同じ局面の 2 分岐で比べる反実仮想（KataGo 起動あり）。

    PYTHONPATH=. python docs/superpowers/specs/calibration-data/enigma-best-reduction/natural_branch_cf.py \
        experiments/selfplay/<dir> --arms S5,S10 [--list] [--max N] [--horizon 4] [--out natural_branch.json]
    python natural_branch_cf.py --report natural_branch.json     # 保存した結果の再集計（KataGo 不要）

自己対局のログで `Natural: played X (mid, ...) instead of Y` が実際に発動した局面すべてについて、Y（最善手）と X（自然な手）を
打った後に「相手の KataGo 最善応手 → 難解＋（差し替えは 3 つとも OFF）」を horizon 手番つづけ、罠の数・E の合計・正しい受けの
見つけやすさ（find_hp）・リードを対で比べる。元は enigma-relax/relax_branch_cf.py。実戦中の KaTrain と同時に走らせないこと。
--winning LEAD,LOSS,HP は勝勢の差し替え（spec §8）用: 差し替え OFF のアームのログから「リード LEAD 以上・net 比べで最善手が勝ち・
enigma9_natural_pick が手を返す」手番を拾い（ヨセも含む）、分岐の前に本物の戦略を ON で 1 回走らせて同じ手を選ぶかも記録する。
--recon DIR,LOGDIR（--winning と一緒に）は自己対局でなく実戦の復元棋譜（selfplay/recon_logs.py の出力）と対局ログから局面を取る。
--size 19 は難解＋19路（設定はユーザーの config のまま・差し替えだけ OFF）。--horizon 0 なら分岐を進めず、ON で選ぶ手だけを見る。--max は局面を等間隔に間引く（結果を見て選ばない）。標準出力は ASCII のみ。
"""

import argparse
import glob
import json
import math
import os
import re
import statistics as st
import sys
import time

os.environ["KIVY_NO_ARGS"] = "1"

RE_NATURAL = re.compile(r"Natural: played (\S+) \(mid, vloss=([-\d.]+), E=([-\d.]+) vs best ([-\d.]+)")
RE_INSTEAD = re.compile(r"instead of (\S+)")
RE_SCORE = re.compile(r"Score (\S+): vloss=([-\d.]+) .*?E=([-\d.]+) cov=[-\d.]+ find_hp=([-\d.]+)")
RE_TRAP = re.compile(r"\] (Deviate|Near|Gamble|Underdog|Overdraft): played (\S+)")


def blocks(path):
    cur = None
    for ln in open(path, encoding="utf-8", errors="replace"):
        if "Enigma" in ln and "Waiting for regular analysis" in ln:
            if cur is not None:
                yield "".join(cur)
            cur = []
        if cur is not None:
            cur.append(ln)
    if cur is not None:
        yield "".join(cur)


def collect(d, arms):
    ai = {}
    for ln in open(os.path.join(d, "moves.jsonl"), encoding="utf-8"):
        r = json.loads(ln)
        if r.get("is_ai") and not r.get("trailing_pass"):
            ai.setdefault((r["arm"], r["seed"]), []).append(r)
    out = []
    for f in sorted(glob.glob(os.path.join(d, "logs", "*.log"))):
        arm, seed, color = os.path.basename(f)[:-4].split("_")
        if arm not in arms:
            continue
        mv = sorted(ai.get((arm, int(seed)), []), key=lambda r: r["depth"])
        bl = list(blocks(f))
        if len(mv) != len(bl):
            print(f"skip game {os.path.basename(f)}: {len(mv)} moves vs {len(bl)} log blocks")
            continue
        for r, b in zip(mv, bl):
            m = RE_NATURAL.search(b)
            if m:
                out.append(
                    {
                        "arm": arm, "seed": int(seed), "color": color, "depth": r["depth"], "lead": r["lead_before_ai"],
                        "natural": m.group(1), "best": RE_INSTEAD.search(b, m.end()).group(1),
                        "vloss": float(m.group(2)), "e": float(m.group(3)), "best_e": float(m.group(4)),
                    }
                )
    return out


def collect_winning(d, arms, lead_min, loss, hp):
    """勝勢の差し替えが発動するはずの手番（差し替え OFF で打たれた局のログから。played は最善手）。"""
    from katrain.core.ai import enigma9_natural_pick

    full = re.compile(r"Score (\S+): vloss=([-\d.]+) .*?E=([-\d.]+) cov=[-\d.]+ find_hp=([-\d.]+) own_hp=([-\d.]+)")
    lead_re = re.compile(r"(?:Spend|Endgame budget): lead[=~]([-\d.]+)")
    ai, out = {}, []
    for ln in open(os.path.join(d, "moves.jsonl"), encoding="utf-8"):
        r = json.loads(ln)
        if r.get("is_ai") and not r.get("trailing_pass"):
            ai.setdefault((r["arm"], r["seed"]), []).append(r)
    for f in sorted(glob.glob(os.path.join(d, "logs", "*.log"))):
        arm, seed, color = os.path.basename(f)[:-4].split("_")
        if arm not in arms:
            continue
        mv, bl = sorted(ai.get((arm, int(seed)), []), key=lambda r: r["depth"]), list(blocks(f))
        if len(mv) != len(bl):
            continue
        for r, b in zip(mv, bl):
            m = lead_re.search(b)
            if "Best move wins" not in b or m is None or float(m.group(1)) < lead_min:
                continue
            sc = [dict(zip(("gtp", "loss", "e", "find", "own_hp"), [x[0]] + [float(v) for v in x[1:]])) for x in full.findall(b)]
            pick = enigma9_natural_pick(sc, r["move"], loss, hp, trap_e=math.inf)
            if pick:
                best = next(c for c in sc if c["gtp"] == r["move"])
                out.append(
                    {
                        "arm": arm, "seed": int(seed), "color": color, "depth": r["depth"], "lead": float(m.group(1)),
                        "natural": pick["gtp"], "best": r["move"], "played": r["move"], "vloss": pick["loss"], "e": pick["e"],
                        "best_e": best["e"], "find": pick["find"], "best_find": best["find"], "run": os.path.basename(d),
                        "dir": d, "yose": "-> yose" in b or "Endgame budget" in b,
                    }
                )
    return out


def collect_real(recon, logdir, lead_min, loss, hp):
    """実戦の復元棋譜とログから、勝勢の差し替えが発動するはずの手番（最善手が 9段のほぼ必ず打つ手なら除く＝歯止めと同じ）。"""
    from katrain.core.ai import ENIGMA9_NATURAL_FORCED_HP, enigma9_natural_pick

    full = re.compile(r"Score (\S+): vloss=([-\d.]+) .*?E=([-\d.]+) cov=[-\d.]+ find_hp=([-\d.]+) own_hp=([-\d.]+)")
    lead_re = re.compile(r"(?:(?:Spend|Endgame budget): |Underdog: window )lead[=~]([-\d.]+)")
    from katrain_debug.runner import load_sgf_to_move

    out = []
    for g in json.load(open(os.path.join(recon, "summary.json"), encoding="utf-8")):
        bl = list(blocks(os.path.join(logdir, g["game"] + ".log")))
        if len(bl) != len(g["turns"]):
            print(f"skip game {g['game']}: {len(g['turns'])} turns vs {len(bl)} log blocks")
            continue
        sgf = os.path.join(recon, g["game"] + ".sgf")
        node, moves = load_sgf_to_move(sgf, 0), []
        while node.children:
            node = node.children[0]
            moves.append((len(moves) + 1, node.move))
        mine = [(d, mv.gtp()) for d, mv in moves if mv.player == g["ai"]]
        if len(mine) != len(bl):
            print(f"skip game {g['game']}: {len(mine)} AI moves in the sgf vs {len(bl)} log blocks")
            continue
        for (depth, played), b in zip(mine, bl):
            m = lead_re.search(b)
            if "Best move wins" not in b or m is None or float(m.group(1)) < lead_min:
                continue
            sc = [dict(zip(("gtp", "loss", "e", "find", "own_hp"), [x[0]] + [float(v) for v in x[1:]])) for x in full.findall(b)]
            if not sc or sc[0]["own_hp"] >= ENIGMA9_NATURAL_FORCED_HP:
                continue
            best = sc[0]
            pick = enigma9_natural_pick(sc, best["gtp"], loss, hp, trap_e=math.inf)
            if pick:
                out.append(
                    {
                        "arm": "real", "seed": g["game"], "color": g["ai"], "depth": depth, "lead": float(m.group(1)),
                        "natural": pick["gtp"], "best": best["gtp"], "played": played, "vloss": pick["loss"], "e": pick["e"],
                        "best_e": best["e"], "find": pick["find"], "best_find": best["find"], "hp": pick["own_hp"], "best_hp": best["own_hp"],
                        "run": "real", "sgf": sgf, "yose": "-> yose" in b or "Endgame budget" in b,
                    }
                )
    return out


def turn_of(text, move, lead):
    """戦略ログ 1 手番 → 打った手が罠か・その E と find_hp。"""
    scores = {m.group(1): (float(m.group(3)), float(m.group(4))) for m in RE_SCORE.finditer(text)}
    trap = bool(RE_TRAP.search(text))
    e, find = scores.get(move, (None, None))
    return {"move": move, "trap": trap, "e": e, "find": find, "lead": lead}


def ci(ds):
    if len(ds) < 2:
        return f"{ds[0] if ds else float('nan'):+.2f} (n={len(ds)})"
    m, half = st.mean(ds), 1.96 * st.stdev(ds) / math.sqrt(len(ds))
    return f"{m:+.2f} [{m - half:+.2f},{m + half:+.2f}] (n={len(ds)})"


def report(rows):
    groups = [("all", rows)] + [(a, [r for r in rows if r["arm"] == a]) for a in sorted({r["arm"] for r in rows})]
    for name, rs in groups:
        print(f"\n{name}: {len(rs)} positions / {len({(r['arm'], r['seed']) for r in rs})} games (natural - best)")
        for h in range(1, max((len(r["best_turns"]) for r in rs), default=0) + 1):
            ok = [r for r in rs if len(r["best_turns"]) >= h and len(r["natural_turns"]) >= h]
            if not ok:
                continue

            def total(r, k, f):
                return sum(f(t) for t in r[k + "_turns"][:h])

            for label, f in (
                ("traps", lambda t: 1.0 if t["trap"] else 0.0),
                ("traps E>=1", lambda t: 1.0 if t["trap"] and (t["e"] or 0) >= 1.0 else 0.0),
                ("sum E of traps", lambda t: (t["e"] or 0.0) if t["trap"] else 0.0),
                ("sum E of played moves", lambda t: t["e"] or 0.0),
            ):
                b, n = [total(r, "best", f) for r in ok], [total(r, "natural", f) for r in ok]
                print(f"  first {h} turns {label:22s} best {st.mean(b):5.2f} natural {st.mean(n):5.2f} diff {ci([y - x for x, y in zip(b, n)])}")
        for k in ("best", "natural"):
            fs = [t["find"] for r in rs for t in r[k + "_turns"] if t["trap"] and t["find"] is not None]
            es = [t["e"] for r in rs for t in r[k + "_turns"] if t["trap"] and t["e"] is not None]
            if fs:
                print(f"  traps after {k:8s} n={len(fs):3d} E median {st.median(es):.2f} find_hp median {st.median(fs):.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", nargs="?")
    ap.add_argument("--arms", default="S5,S10")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--max", type=int, default=0)
    ap.add_argument("--horizon", type=int, default=4)
    ap.add_argument("--out")
    ap.add_argument("--report")
    ap.add_argument("--winning", help="LEAD,LOSS,HP")
    ap.add_argument("--recon", help="DIR,LOGDIR")
    ap.add_argument("--size", type=int, default=13)
    args = ap.parse_args()
    if args.report:
        report(json.load(open(args.report, encoding="utf-8")))
        return
    if args.winning:
        lead, loss, hp = (float(x) for x in args.winning.split(","))
        pos = collect_real(*args.recon.split(","), lead, loss, hp) if args.recon else [p for d in args.dir.split(",") for p in collect_winning(d, args.arms.split(","), lead, loss, hp)]
    else:
        pos = collect(args.dir, args.arms.split(","))
    print(f"positions: {len(pos)}")
    if args.max and len(pos) > args.max:
        pos = [pos[int(i * len(pos) / args.max)] for i in range(args.max)]
        print(f"evenly thinned to {len(pos)}")
    if args.list:
        for p in pos:
            print(f"  {p['arm']} {p['seed']} {p['color']} d{p['depth']} lead {p['lead']:+.1f} {p['best']}->{p['natural']} vloss {p['vloss']:.2f} E {p['e']:.2f}/{p['best_e']:.2f}")
        return

    from katrain.core.ai import STRATEGY_REGISTRY
    from katrain.core.constants import AI_ENIGMA_13_PLUS, AI_ENIGMA_19_PLUS, DATA_FOLDER
    from katrain.core.engine import KataGoEngine
    from katrain.core.sgf_parser import Move
    from katrain_debug.katrain_stub import KaTrainStub
    from katrain_debug.runner import DebugGame, load_sgf_to_move

    strategy, pre = {13: (AI_ENIGMA_13_PLUS, "enigma13plus_"), 19: (AI_ENIGMA_19_PLUS, "enigma19plus_")}[args.size]
    stub = KaTrainStub(os.path.expanduser(os.path.join(DATA_FOLDER, "config.json")), debug_level=1, quiet=True)
    settings = dict(stub.config(f"ai/{strategy}") or {})
    for phase in ("opening", "mid", "yose"):
        settings[f"{pre}{phase}_natural_loss"] = 0.0
    settings[pre + "winning_natural_lead"] = 0.0
    if args.size == 13:
        settings["enigma13plus_opening_humanstyle_moves"] = 20  # 元の対局と同じ
    engine = KataGoEngine(stub, stub.config("engine"))

    def wait(node):
        node.analyze(engine)
        t0 = time.time()
        while not node.analysis_complete:
            time.sleep(0.02)
            engine.check_alive(exception_if_dead=True)
            if time.time() - t0 > 120:
                raise SystemExit("analysis timeout")

    results = []
    try:
        for i, p in enumerate(pos):
            node = load_sgf_to_move(p.get("sgf") or os.path.join(p.get("dir", args.dir), "sgf", f"{p['arm']}_{p['seed']}_{p['color']}.sgf"), p["depth"] - 1)
            actual = node.children[0].move.gtp() if node.children else None
            if actual != p.get("played", p["natural"]):
                print(f"skip {p['arm']} {p['seed']} d{p['depth']}: sgf {actual} vs log {p.get('played', p['natural'])}")
                continue
            root = node
            while root.parent:
                root = root.parent
            rec = dict(p)
            if args.winning:
                game = DebugGame(katrain=stub, engine=engine, move_tree=root)
                game.set_current_node(node)
                stub.game = game
                wait(node)
                del stub.logs[:]
                on = {**settings, pre + "winning_natural_lead": lead, pre + "winning_natural_loss": loss, pre + "natural_min_hp": hp}
                move, _expl = STRATEGY_REGISTRY[strategy](game, on).generate_move()
                text = "\n".join(str(m) for m, _lvl in stub.logs)
                rec["on_move"] = move.gtp()
                rec["on_kind"] = "winning" if re.search(r"Natural: played \S+ \((mid|yose) winning", text) else "forced" if "near-forced" in text else "best" if "Best move wins" in text or "admissible=0" in text else "trap" if RE_TRAP.search(text) else "other"
            for label in ("best", "natural"):
                game = DebugGame(katrain=stub, engine=engine, move_tree=root)
                game.set_current_node(node)
                stub.game = game
                cur = game.play(Move.from_gtp(p[label], player=node.next_player))
                turns = []
                for _ in range(args.horizon):
                    wait(cur)
                    reply = cur.candidate_moves[0]["move"]
                    nxt = game.play(Move.from_gtp(reply, player=cur.next_player))
                    wait(nxt)
                    del stub.logs[:]
                    move, _expl = STRATEGY_REGISTRY[strategy](game, settings).generate_move()
                    lead = (1 if p["color"] == "B" else -1) * nxt.analysis["root"]["scoreLead"]
                    turns.append(turn_of("\n".join(str(m) for m, _lvl in stub.logs), move.gtp(), lead))
                    if move.is_pass or reply == "pass":
                        break
                    cur = game.play(move)
                rec[label + "_turns"] = turns
            results.append(rec)
            if args.out:
                json.dump(results, open(args.out, "w", encoding="utf-8"), indent=1)

            def seq(ts):
                return " ".join(f"T{t['e'] or 0:.1f}" if t["trap"] else "b" for t in ts)

            print(f"[{i + 1}/{len(pos)}] {p['arm']} {p['seed']} d{p['depth']} {p['best']}->{p['natural']} | best: {seq(rec['best_turns'])} | natural: {seq(rec['natural_turns'])}", flush=True)
    finally:
        engine.shutdown(finish=False)
    report(results)


if __name__ == "__main__":
    main()
