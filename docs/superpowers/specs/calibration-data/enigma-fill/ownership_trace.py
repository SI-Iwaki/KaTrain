# -*- coding: utf-8 -*-
"""SGF の手を KataGo（ownership つき）で解析し、「どちらの地がどれだけ残っているか」の推移を出す（KataGo を起動する）。

    # 実戦（recon_logs.py の出力）: <dir>/summary.json の局 → <dir>/trace_<game>.json（全手）
    python docs/superpowers/specs/calibration-data/enigma-fill/ownership_trace.py [--dir DIR] [GAME ...]
    # 自己対局の実行ディレクトリ: games.jsonl の局 → <run>/fill_trace/<arm>_<seed>_<色>.json（--every 手ごと＋最終手）
    python docs/superpowers/specs/calibration-data/enigma-fill/ownership_trace.py --selfplay experiments/selfplay/<dir> --every 10

1 手 1 行（AI 視点）: depth / lead / stdev（scoreStdev）と、点の内訳
  ai_terr / opp_terr … 確定した空点（|ownership| >= 0.9）を持ち主で分けたもの＝地
  open … どちらの地とも決まっていない空点（|ownership| < 0.9）
  ai_terr8 / opp_terr8 … しきい値を 0.8 にした地（感度の確認用）
  ai_dead / opp_dead … 盤上に残っている死んだ石（石の色から見た ownership <= -0.6）
  ai_weak / opp_weak … 生死が決まっていない石（|ownership| < 0.6）
  ai_live / opp_live … 生きている石
  unsettled … |ownership| < 0.6 の点（石も空点も）
  empties / caps_by_ai / caps_by_opp / big（最大の連結した空き領域）/ groups
と、最終局面の石と ownership。実戦中の KaTrain と同時に走らせない。
"""
import argparse
import json
import os
import re
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["KIVY_NO_ARGS"] = "1"

from katrain.core.game import KaTrainSGF  # noqa: E402
from katrain.core.engine import KataGoEngine  # noqa: E402
from katrain_debug.katrain_stub import KaTrainStub  # noqa: E402
from katrain_debug.runner import DebugGame  # noqa: E402
from fill_report import MOVE_RE, SETUP_RE, play, snapshot  # noqa: E402

WEAK = 0.6
SETTLED = 0.9


def boards(sgf_text):
    """[(board dict, caps by B, caps by W)] for root and after each move; coords (x, y) with y from the top."""
    n = int(re.search(r"SZ\[(\d+)", sgf_text).group(1))
    board = {}
    for col, pts in SETUP_RE.findall(sgf_text):
        for a in re.findall(r"\[([a-z]{2})\]", pts):
            board[(ord(a[0]) - 97, ord(a[1]) - 97)] = col
    caps = {"B": 0, "W": 0}
    out = [(dict(board), 0, 0)]
    for col, a in MOVE_RE.findall(sgf_text):
        if a and a != "tt":
            caps[col] += play(board, col, (ord(a[0]) - 97, ord(a[1]) - 97), n)
        out.append((dict(board), caps["B"], caps["W"]))
    return n, out


def classify(own, board, size, ai):
    sign = 1 if ai == "B" else -1
    c = dict(ai_terr=0, opp_terr=0, open=0, ai_dead=0, opp_dead=0, ai_weak=0, opp_weak=0, ai_live=0, opp_live=0, unsettled=0)
    c.update(ai_terr8=0, opp_terr8=0)  # しきい値 0.8 での地（感度の確認用）
    for y in range(size):
        for x in range(size):
            o = own[y * size + x] * sign  # AI 視点
            col = board.get((x, y))
            if abs(o) < WEAK:
                c["unsettled"] += 1
            if col is None:
                if o >= 0.8:
                    c["ai_terr8"] += 1
                elif o <= -0.8:
                    c["opp_terr8"] += 1
                if o >= SETTLED:
                    c["ai_terr"] += 1
                elif o <= -SETTLED:
                    c["opp_terr"] += 1
                else:
                    c["open"] += 1
            else:
                mine = col == ai
                s = o if mine else -o  # 石の持ち主から見た ownership
                who = "ai" if mine else "opp"
                if s <= -WEAK:
                    c[who + "_dead"] += 1
                elif s < WEAK:
                    c[who + "_weak"] += 1
                else:
                    c[who + "_live"] += 1
    return c


def trace(stub, engine, path, ai, visits, every=1, timeout=900):
    text = open(path, encoding="utf-8", errors="replace").read()
    size, bs = boards(text)
    root = KaTrainSGF.parse_file(path)
    game = DebugGame(katrain=stub, engine=engine, move_tree=root)
    stub.game = game
    nodes = [root]
    n = root
    while n.children:
        n = n.children[0]
        nodes.append(n)
    if len(nodes) != len(bs):
        raise ValueError("node count %d != replay %d (%s)" % (len(nodes), len(bs), path))
    last_real = len(nodes) - 1
    while last_real > 0 and nodes[last_real].move and nodes[last_real].move.is_pass:
        last_real -= 1  # 末尾のパスは同じ盤
    idx = sorted(set(list(range(0, last_real + 1, every)) + [last_real]))
    res = {}

    def make_cb(i):
        def cb(result, partial_result):
            if not partial_result:
                res[i] = result

        return cb

    def make_err(i):
        def err(e):
            res[i] = {"error": str(e)}

        return err

    for i in idx:
        engine.request_analysis(nodes[i], make_cb(i), error_callback=make_err(i), visits=visits, ownership=True, include_policy=False)
    t0 = time.time()
    while len(res) < len(idx):
        time.sleep(0.2)
        engine.check_alive(exception_if_dead=True)
        if time.time() - t0 > timeout:
            print("TIMEOUT", path, len(res), "/", len(idx), flush=True)
            break
    sign = 1 if ai == "B" else -1
    rows, errors, last_own = [], 0, None
    for i in idx:
        r = res.get(i)
        if not r or "ownership" not in r:
            errors += 1
            continue
        own = r["ownership"]
        board, cap_b, cap_w = bs[i]
        snap = snapshot(board, size, cap_b + cap_w)
        ri = r["rootInfo"]
        row = dict(depth=i, player=(nodes[i].player if i else None), lead=sign * ri["scoreLead"], stdev=ri.get("scoreStdev"))
        row.update(classify(own, board, size, ai))
        row.update(
            empties=snap["empties"],
            big=snap["big"],
            groups=snap["groups"],
            caps_by_ai=cap_b if ai == "B" else cap_w,
            caps_by_opp=cap_w if ai == "B" else cap_b,
        )
        rows.append(row)
        last_own = own
    final_board = [[x, y, c] for (x, y), c in bs[last_real][0].items()]
    data = dict(size=size, ai=ai, n_moves=len(nodes) - 1, visits=visits, every=every, errors=errors, rows=rows, final_board=final_board)
    data["final_ownership"] = [round(v, 2) for v in (last_own or [])]
    return data, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("games", nargs="*")
    ap.add_argument("--dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "recon"))
    ap.add_argument("--selfplay", default=None, help="自己対局の実行ディレクトリ（games.jsonl を読む）")
    ap.add_argument("--arms", default=None, help="--selfplay のときのアーム（カンマ区切り・既定は全部）")
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--visits", type=int, default=500)
    ap.add_argument("--config", default=os.path.expanduser("~/.katrain/config.json"))
    args = ap.parse_args()

    jobs = []  # (name, sgf path, ai colour, out path, extra)
    if args.selfplay:
        out_dir = os.path.join(args.selfplay, "fill_trace")
        os.makedirs(out_dir, exist_ok=True)
        arms = set(args.arms.split(",")) if args.arms else None
        for line in open(os.path.join(args.selfplay, "games.jsonl"), encoding="utf-8"):
            g = json.loads(line)
            if g.get("result") == "aborted" or not g.get("sgf") or (arms and g["arm"] not in arms):
                continue
            name = "%s_%s_%s" % (g["arm"], g["seed"], g["ai_color"])
            extra = dict(arm=g["arm"], seed=g["seed"], end_reason=g.get("end_reason"), result=g.get("result"), final_lead=g.get("final_lead"))
            jobs.append((name, os.path.join(args.selfplay, g["sgf"].replace("\\", "/")), g["ai_color"], os.path.join(out_dir, name + ".json"), extra))
    else:
        summ = json.load(open(os.path.join(args.dir, "summary.json"), encoding="utf-8"))
        by = {s["game"]: s for s in summ}
        for g in args.games or [s["game"] for s in summ]:
            jobs.append((g, os.path.join(args.dir, g + ".sgf"), by[g]["ai"], os.path.join(args.dir, "trace_" + g + ".json"), dict(problems=by[g].get("problems"))))

    stub = KaTrainStub(args.config, debug_level=0, quiet=True)
    engine = KataGoEngine(stub, stub.config("engine"))
    try:
        for name, sgf, ai, out_path, extra in jobs:
            if os.path.exists(out_path):
                continue
            try:
                data, secs = trace(stub, engine, sgf, ai, args.visits, args.every)
            except ValueError as e:
                print("SKIP", name, e, flush=True)
                continue
            data.update(game=name, **extra)
            json.dump(data, open(out_path, "w", encoding="utf-8"))
            print("%s ai=%s moves=%d rows=%d errors=%d %.0fs" % (name, ai, data["n_moves"], len(data["rows"]), data["errors"], secs), flush=True)
    finally:
        engine.shutdown(finish=False)


if __name__ == "__main__":
    main()
