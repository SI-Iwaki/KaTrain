# -*- coding: utf-8 -*-
"""experiments/selfplay/*/ の 13路・double_pass で終わった局をまとめ、終局時の空点と各要因の相関を出す（KataGo 不要・出力は ASCII）。

    python docs/superpowers/specs/calibration-data/enigma-fill/pool_double_pass.py [--before 20261119]

--before YYYYMMDD: ディレクトリ名の日付がこれより前の実行だけを使う（2026-11-19 の 232 局の再現は --before 20261119）。
"""

import argparse
import glob
import json
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fill_report import replay  # noqa: E402


def corr(xs, ys):
    mx, my = st.mean(xs), st.mean(ys)
    sx = sum((x - mx) ** 2 for x in xs) ** 0.5
    sy = sum((y - my) ** 2 for y in ys) ** 0.5
    return float("nan") if sx == 0 or sy == 0 else sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="experiments/selfplay")
    ap.add_argument("--before", default=None)
    args = ap.parse_args()

    rows = []
    for d in sorted(glob.glob(os.path.join(args.root, "*", ""))):
        name = os.path.basename(os.path.normpath(d))
        if args.before and name[:8].isdigit() and name[:8] >= args.before:
            continue
        p = os.path.join(d, "games.jsonl")
        if not os.path.exists(p):
            continue
        for line in open(p, encoding="utf-8"):
            try:
                g = json.loads(line)
            except Exception:
                continue
            if str(g.get("size")) != "13" or g.get("end_reason") != "double_pass" or not g.get("sgf"):
                continue
            sp = os.path.join(d, g["sgf"].replace("\\", "/"))
            if not os.path.exists(sp):
                continue
            s = replay(sp, ())["end"]
            rows.append(
                dict(
                    s,
                    lead=abs(g.get("final_lead") or 0.0),
                    moves=g.get("n_moves"),
                    strategy=str(g.get("strategy")).split(":")[0],
                )
            )

    e = [r["empties"] for r in rows]
    q = st.quantiles(e, n=4)
    print("double_pass 13x13 games:", len(rows))
    print("empties: min %d  p25 %.0f  median %.0f  p75 %.0f  max %d" % (min(e), q[0], st.median(e), q[2], max(e)))
    print("empties <= 20: %d ; <= 30: %d" % (sum(v <= 20 for v in e), sum(v <= 30 for v in e)))
    for k in ("big", "moves", "caps", "groups", "lead"):
        print("corr(empties, %s) = %+.2f" % ("|final lead|" if k == "lead" else k, corr([r[k] for r in rows], e)))
    by = {}
    for r in rows:
        by.setdefault(r["strategy"], []).append(r["empties"])
    for k, v in sorted(by.items(), key=lambda kv: -len(kv[1])):
        print("  %-16s n=%3d  empties median %.0f (%d-%d)" % (k, len(v), st.median(v), min(v), max(v)))


if __name__ == "__main__":
    main()
