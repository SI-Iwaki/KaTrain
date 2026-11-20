# -*- coding: utf-8 -*-
"""自己対局の実行ディレクトリから「盤の埋まり方」をアームごとに集計する（KataGo 不要・出力は ASCII）。

    python docs/superpowers/specs/calibration-data/enigma-fill/fill_report.py experiments/selfplay/<dir> [<dir2> ...] [--base E]

SGF を石取りつきで再生し、終局時と固定手数（既定 120 / 150 手）の 空点・最大の連結した空き領域・
取り石・石群数を数える。取られていない死石は石として数える（ownership は見ない）。
--base のアームとの差は同じ seed・同じ色の局を対にして出す。実行ディレクトリを複数渡すとアームを合わせて集計する
（同じ seed-base で足したアームを、前の実行のアームと対にするとき）。
"""

import argparse
import json
import os
import re
import statistics as st

MOVE_RE = re.compile(r";\s*([BW])\[([a-z]{0,2})\]")
SETUP_RE = re.compile(r"A([BW])((?:\[[a-z]{2}\])+)")


def neighbors(p, n):
    x, y = p
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        q = (x + dx, y + dy)
        if 0 <= q[0] < n and 0 <= q[1] < n:
            yield q


def group(board, p, n):
    col = board[p]
    seen = {p}
    stack = [p]
    libs = set()
    while stack:
        c = stack.pop()
        for q in neighbors(c, n):
            v = board.get(q)
            if v is None:
                libs.add(q)
            elif v == col and q not in seen:
                seen.add(q)
                stack.append(q)
    return seen, libs


def play(board, col, p, n):
    board[p] = col
    cap = 0
    opp = "W" if col == "B" else "B"
    for q in list(neighbors(p, n)):
        if board.get(q) == opp:
            g, libs = group(board, q, n)
            if not libs:
                for s in g:
                    del board[s]
                cap += len(g)
    g, libs = group(board, p, n)
    if not libs:
        for s in g:
            del board[s]
    return cap


def snapshot(board, n, caps):
    seen = set()
    regions = []
    for x in range(n):
        for y in range(n):
            p = (x, y)
            if p in board or p in seen:
                continue
            stack = [p]
            seen.add(p)
            size = 0
            while stack:
                c = stack.pop()
                size += 1
                for q in neighbors(c, n):
                    if q not in board and q not in seen:
                        seen.add(q)
                        stack.append(q)
            regions.append(size)
    gseen = set()
    groups = 0
    for p in board:
        if p not in gseen:
            g, _ = group(board, p, n)
            gseen |= g
            groups += 1
    return {
        "empties": n * n - len(board),
        "big": max(regions) if regions else 0,
        "regions10": sum(1 for s in regions if s >= 10),
        "caps": caps,
        "groups": groups,
    }


def replay(path, checkpoints):
    txt = open(path, encoding="utf-8", errors="replace").read()
    n = int(re.search(r"SZ\[(\d+)", txt).group(1))
    board = {}
    for col, pts in SETUP_RE.findall(txt):
        for a in re.findall(r"\[([a-z]{2})\]", pts):
            board[(ord(a[0]) - 97, ord(a[1]) - 97)] = col
    caps = 0
    out = {}
    for i, (col, a) in enumerate(MOVE_RE.findall(txt), 1):
        if a and a != "tt":
            caps += play(board, col, (ord(a[0]) - 97, ord(a[1]) - 97), n)
        if i in checkpoints:
            out[i] = snapshot(board, n, caps)
    out["end"] = snapshot(board, n, caps)
    return out


def med(vals):
    vals = [v for v in vals if v is not None]
    return "%6.1f" % st.median(vals) if vals else "     -"


def mean_se(vals):
    if len(vals) < 2:
        return "n=%d" % len(vals)
    return "%+.1f +- %.1f (n=%d)" % (st.mean(vals), st.stdev(vals) / len(vals) ** 0.5, len(vals))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", nargs="+")
    ap.add_argument("--base", default=None, help="paired differences against this arm")
    ap.add_argument("--checkpoints", default="120,150")
    args = ap.parse_args()
    cps = [int(c) for c in args.checkpoints.split(",") if c]

    games = []
    for run_dir in args.run_dir:
        for line in open(os.path.join(run_dir, "games.jsonl"), encoding="utf-8"):
            g = json.loads(line)
            if g.get("result") == "aborted" or not g.get("sgf"):
                continue
            sp = os.path.join(run_dir, g["sgf"].replace("\\", "/"))
            if not os.path.exists(sp):
                continue
            g["_snap"] = replay(sp, cps)
            games.append(g)

    arms = []
    for g in games:
        if g["arm"] not in arms:
            arms.append(g["arm"])

    def val(g, when, key):
        s = g["_snap"].get(when)
        return s[key] if s else None

    print("run:", " + ".join(args.run_dir), " games:", len(games))
    print()
    print(
        "arm  n  win  dpass cap | moves | END(all): empties  big  caps groups | END(double_pass): empties  big | own_loss opp_loss own_top1 opp_top1"
    )
    for a in arms:
        rs = [g for g in games if g["arm"] == a]
        dp = [g for g in rs if g.get("end_reason") == "double_pass"]
        print(
            "%-4s %2d  %2d   %2d   %2d  | %s | %s %s %s %s | %s %s | %s %s %s %s"
            % (
                a,
                len(rs),
                sum(g.get("result") == "win" for g in rs),
                len(dp),
                sum(g.get("end_reason") == "move_cap" for g in rs),
                med(g.get("n_moves") for g in rs),
                med(val(g, "end", "empties") for g in rs),
                med(val(g, "end", "big") for g in rs),
                med(val(g, "end", "caps") for g in rs),
                med(val(g, "end", "groups") for g in rs),
                med(val(g, "end", "empties") for g in dp),
                med(val(g, "end", "big") for g in dp),
                med(g.get("own_mean_ptloss") for g in rs),
                med(g.get("opp_mean_ptloss") for g in rs),
                med(100 * g["own_top1"] if g.get("own_top1") is not None else None for g in rs),
                med(100 * g["opp_top1"] if g.get("opp_top1") is not None else None for g in rs),
            )
        )
    for c in cps:
        print()
        print("at move %d: arm  n  empties  big  regions>=10  caps  groups (medians)" % c)
        for a in arms:
            rs = [g for g in games if g["arm"] == a and c in g["_snap"]]
            print(
                "            %-4s %2d %s %s %s %s %s"
                % (
                    a,
                    len(rs),
                    med(val(g, c, "empties") for g in rs),
                    med(val(g, c, "big") for g in rs),
                    med(val(g, c, "regions10") for g in rs),
                    med(val(g, c, "caps") for g in rs),
                    med(val(g, c, "groups") for g in rs),
                )
            )

    print()
    print("empties at END, sorted, per arm:")
    for a in arms:
        rs = [g for g in games if g["arm"] == a]
        print("  %-4s" % a, sorted(val(g, "end", "empties") for g in rs))

    if args.base and args.base in arms:
        base = {(g["seed"], g.get("ai_color")): g for g in games if g["arm"] == args.base}
        print()
        print("paired differences vs %s (same seed and color; mean +- se):" % args.base)
        for a in arms:
            if a == args.base:
                continue
            pairs = [
                (g, base[(g["seed"], g.get("ai_color"))])
                for g in games
                if g["arm"] == a and (g["seed"], g.get("ai_color")) in base
            ]
            line = ["  %-4s" % a]
            for when, key in (("end", "empties"), ("end", "big"), ("end", "caps")) + tuple(
                (c, k) for c in cps for k in ("big", "caps")
            ):
                d = [
                    val(x, when, key) - val(y, when, key)
                    for x, y in pairs
                    if val(x, when, key) is not None and val(y, when, key) is not None
                ]
                line.append("%s@%s %s" % (key, when, mean_se(d)))
            print(" | ".join(line))
            d = [
                x["opp_mean_ptloss"] - y["opp_mean_ptloss"]
                for x, y in pairs
                if x.get("opp_mean_ptloss") is not None and y.get("opp_mean_ptloss") is not None
            ]
            print("        opp_mean_ptloss %s" % mean_se(d))


if __name__ == "__main__":
    main()
