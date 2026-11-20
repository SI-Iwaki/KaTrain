# -*- coding: utf-8 -*-
"""候補の中に「狙いに合う手」がどれだけあるかの反実仮想（2026-11-20・KataGo を起動する）。

狙い（ユーザーの定義）: こちらも相手も簡明に地を取れない状態を保つ。相手の大石を攻めて取る。振り替わりも可。
実戦の AI の手番ごとに、難解＋が今のユーザー設定で調べる挑戦者（最善手＋安い順 7 手＋spread）に
「9 段が打ちそうな手（親局面の humanPolicy 上位）」と実際に打った手を足し、候補ごとに
  - 難解と同じ尺度: 検証済みの損失 vloss・着手後勝率・E・応手の見つけにくさ（clean 500v + humanSL 9d 8v）
  - 打った後の盤（相手番）の ownership から: 確定した地（自分 / 相手）・未定の空点・不安定な石・死んだ石・
    不安定な石群（連結した石の ownership 平均の絶対値 < 0.6・3 子以上）の石数（自分 / 相手）
を記録する。集計は inventory_report.py。

    python docs/superpowers/specs/calibration-data/enigma-fill/inventory_cf.py [--dir DIR] [--every 1] [GAME ...]

出力は <dir>/inv_<game>.json（局ごと・既にあれば飛ばす）。実戦中の KaTrain と同時に走らせない。
子局面の clean は next_move ではなく実ノードで撃つ（next_move は ownership が強制 OFF になるため）。
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "enigma-deep"))
os.environ["KIVY_NO_ARGS"] = "1"

from katrain.core import ai  # noqa: E402
from katrain.core.engine import KataGoEngine  # noqa: E402
from katrain.core.game import KaTrainSGF, Move  # noqa: E402
from katrain_debug.katrain_stub import KaTrainStub  # noqa: E402
from katrain_debug.runner import DebugGame  # noqa: E402

from deep_cf import extract, rounded, run_batch, wait_node  # noqa: E402
from fill_report import group, play  # noqa: E402
from ownership_trace import boards, classify  # noqa: E402

DEPTH_LO, DEPTH_HI = 10, 140
NATURAL_TOP = 6  # 親局面の humanPolicy 上位から足す手数
NATURAL_MIN_HP = 0.03
UNSTABLE = 0.6
UNSTABLE_MIN = 3


def unstable_groups(own, board, size, ai):
    """連結した石群ごとの ownership 平均（持ち主から見た値）が UNSTABLE 未満の群の石数。-> dict"""
    out = dict(ai_unst=0, opp_unst=0, ai_unst_max=0, opp_unst_max=0)
    seen = set()
    for p, col in board.items():
        if p in seen:
            continue
        g, _ = group(board, p, size)
        seen |= g
        if len(g) < UNSTABLE_MIN:
            continue
        s = 1 if col == "B" else -1
        avg = sum(own[y * size + x] * s for x, y in g) / len(g)
        if abs(avg) < UNSTABLE:
            who = "ai" if col == ai else "opp"
            out[who + "_unst"] += len(g)
            out[who + "_unst_max"] = max(out[who + "_unst_max"], len(g))
    return out


def probe_turn(engine, game, node, settings, board_before, size):
    player = node.next_player
    sign = 1 if player == "B" else -1
    bs = game.board_size
    game.set_current_node(node)
    node.analyze(engine)
    if not wait_node(node, engine):
        return None
    root_lead = (node.analysis.get("root") or {}).get("scoreLead")
    cands = node.candidate_moves
    if root_lead is None or not cands or cands[0]["move"] == "pass":
        return None
    lead = sign * root_lead
    best_gtp = cands[0]["move"]
    strat = ai.Enigma13PlusStrategy(game, settings)
    max_loss = float(strat._setting("max_loss"))
    large = float(strat._setting("large_lead_max_loss"))
    min_wr = float(strat._setting("min_winrate"))
    target = float(strat._setting("target_score"))
    cap, cw, _budget = ai.enigma9_spending_plan(lead, target, max_loss, large)
    candidates, _n = ai.parity9_build_candidates(cands, player=player, min_visits=ai.ENIGMA9_POOL_MIN_VISITS)
    pool = ai.enigma9_admissible(candidates, best_gtp, cap, min_wr)
    shortlist = [c["gtp"] for c in (strat._shortlist(pool) if pool else [])]
    by_gtp = {c["gtp"]: c for c in candidates}
    kata = {c["move"]: c for c in cands}
    played = node.children[0].move.gtp() if node.children and node.children[0].move else None

    hp_kwargs = dict(include_policy=True, ownership=False, visits=ai.ENIGMA9_HP_CHILD_VISITS)
    hp_kwargs["extra_settings"] = {"humanSLProfile": ai.ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False}
    parent_hp = run_batch(engine, [((None, "parent_hp"), node, hp_kwargs)], timeout=120).get((None, "parent_hp"))
    if not parent_hp or "humanPolicy" not in parent_hp:
        return None
    own_hp_of = ai.enigma9_hp_lookup(parent_hp["humanPolicy"], bs)
    natural = sorted((g for g in kata if g != "pass" and (own_hp_of(g) or 0) >= NATURAL_MIN_HP), key=lambda g: -own_hp_of(g))[:NATURAL_TOP]

    gtps = []
    for g in [best_gtp] + shortlist + natural + ([played] if played else []):
        if g and g != "pass" and g not in gtps:
            gtps.append(g)
    n_main = len(node.children)
    jobs, child_of = [], {}
    for g in gtps:
        mv = Move.from_gtp(g, player=player)
        child = node.play(mv)  # 本譜の手なら既存の子・それ以外は一時的な子（あとで外す）
        child_of[g] = child
        clean_kwargs = dict(ownership=True, include_policy=False, visits=ai.ENIGMA9_CHILD_VISITS)
        clean_kwargs["extra_settings"] = {"ignorePreRootHistory": False}
        jobs.append(((g, "clean"), child, clean_kwargs))
        hp_child = dict(next_move=mv, include_policy=True, visits=ai.ENIGMA9_HP_CHILD_VISITS)
        hp_child["extra_settings"] = {"humanSLProfile": ai.ENIGMA9_HUMAN_PROFILE, "ignorePreRootHistory": False}
        jobs.append(((g, "hp"), node, hp_child))
    t0 = time.time()
    try:
        res = run_batch(engine, jobs, timeout=300)
    finally:
        del node.children[n_main:]  # 一時的な子を外す（本譜の子は先頭に残る）
    secs = time.time() - t0
    best_m = extract(res.get((best_gtp, "clean")), res.get((best_gtp, "hp")), player, bs)
    if best_m is None:
        return None
    row = dict(depth=node.depth, player=player, lead=lead, cap=cap, cw=cw, min_wr=min_wr, best=best_gtp, played=played)
    row.update(n_pool=len(pool), secs=secs, moves=[])
    for g in gtps:
        clean = res.get((g, "clean"))
        m = extract(clean, res.get((g, "hp")), player, bs)
        if m is None or "ownership" not in clean:
            continue  # 着手禁止点・プローブ失敗
        mv = Move.from_gtp(g, player=player)
        board = dict(board_before)
        caught = play(board, player, (mv.coords[0], size - 1 - mv.coords[1]), size)
        own = clean["ownership"]
        feat = classify(own, board, size, player)
        feat.update(unstable_groups(own, board, size, player))
        c = by_gtp.get(g) or {}
        d = dict(gtp=g, vloss=best_m["lead_after"] - m["lead_after"], wr_after=m["wr_after"], e=m["e"], find=m["find"])
        d.update(e_fooled=m["e_fooled"], p_fooled=m["p_fooled"], own_hp=own_hp_of(g), root_visits=(kata.get(g) or {}).get("visits", 0))
        d.update(raw_loss=c.get("loss"), in_pool=any(p["gtp"] == g for p in pool), in_shortlist=g in shortlist, natural=g in natural)
        d.update(caught=caught, score_stdev=m["score_stdev"], **feat)
        row["moves"].append(d)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("games", nargs="*")
    ap.add_argument("--dir", default=os.path.join(HERE, "recon"))
    ap.add_argument("--every", type=int, default=1, help="AI の手番を何手番おきに取るか")
    args = ap.parse_args()
    summ = json.load(open(os.path.join(args.dir, "summary.json"), encoding="utf-8"))
    by = {s["game"]: s for s in summ}
    games = args.games or [s["game"] for s in summ]
    cfg_path = os.path.expanduser("~/.katrain/config.json")
    settings = json.load(open(cfg_path, encoding="utf-8"))["ai"]["ai:enigma13plus"]
    json.dump(settings, open(os.path.join(args.dir, "inv_settings.json"), "w", encoding="utf-8"), indent=1)
    stub = KaTrainStub(cfg_path, debug_level=0, quiet=True)
    engine = KataGoEngine(stub, stub.config("engine"))
    t_all = time.time()
    try:
        for g in games:
            out_path = os.path.join(args.dir, "inv_" + g + ".json")
            if os.path.exists(out_path):
                continue
            ai_color = by[g]["ai"]
            sgf_path = os.path.join(args.dir, g + ".sgf")
            size, bs = boards(open(sgf_path, encoding="utf-8").read())
            root = KaTrainSGF.parse_file(sgf_path)
            game = DebugGame(katrain=stub, engine=engine, move_tree=root)
            stub.game = game
            n, t0, rows, k = root, time.time(), [], 0
            while n.children:
                n = n.children[0]
                if n.next_player != ai_color or not (DEPTH_LO <= n.depth < DEPTH_HI) or not n.children:
                    continue
                k += 1
                if (k - 1) % args.every:
                    continue
                row = probe_turn(engine, game, n, settings, bs[n.depth][0], size)
                if row is None:
                    continue
                row["game"] = g
                rows.append(row)
            json.dump(rounded(rows), open(out_path, "w", encoding="utf-8"), separators=(",", ":"))
            print("%s ai=%s turns=%d %.0fs" % (g, ai_color, len(rows), time.time() - t0), flush=True)
    finally:
        engine.shutdown(finish=False)
    print("done in %.0fs" % (time.time() - t_all), flush=True)


if __name__ == "__main__":
    main()
