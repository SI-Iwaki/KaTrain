# -*- coding: utf-8 -*-
"""ownership_trace.py --selfplay の出力をアームごとに集計する（KataGo 不要・出力は ASCII）。

    python docs/superpowers/specs/calibration-data/enigma-fill/trace_report.py experiments/selfplay/<dir> [<dir2> ...] [--base E]

固定手数（既定 60 / 80 / 100 / 120）と最終局面で、AI 視点の
  terr_nk（両者の確定した地から取った石の跡ぶんを引いたもの）/ terr（両者の確定した地）/ opp_terr / ai_terr / open（未定の空点）/
  unsettled（|ownership| < 0.6 の点）/
  kill（取った石 + 盤上の相手の死んだ石）/ lost（取られた石 + 盤上の自分の死んだ石）/ weak（生死不明の石・両者）/ lead
の中央値と、--base のアームとの対の差（同じ seed・同じ色・平均 ± 標準誤差）を出す。
"""

import argparse
import glob
import json
import os
import statistics as st

KEYS = ("terr_nk", "terr", "opp_terr", "ai_terr", "open", "unsettled", "weak", "kill", "lost", "lead")


def load(run_dirs):
    games = []
    for d in run_dirs:
        for p in sorted(glob.glob(os.path.join(d, "fill_trace", "*.json"))):
            g = json.load(open(p, encoding="utf-8"))
            for r in g["rows"]:
                r["kill"] = r["caps_by_ai"] + r["opp_dead"]
                r["lost"] = r["caps_by_opp"] + r["ai_dead"]
                r["weak"] = r["ai_weak"] + r["opp_weak"]
                r["terr"] = r["ai_terr"] + r["opp_terr"]
                r["terr_nk"] = max(0, r["ai_terr"] - r["caps_by_ai"]) + max(0, r["opp_terr"] - r["caps_by_opp"])
            g["_at"] = {r["depth"]: r for r in g["rows"]}
            g["_at"]["end"] = g["rows"][-1]
            games.append(g)
    return games


def med(v):
    return "%6.1f" % st.median(v) if v else "     -"


def mean_se(v):
    if len(v) < 2:
        return "n=%d" % len(v)
    return "%+6.1f +- %4.1f (n=%d)" % (st.mean(v), st.stdev(v) / len(v) ** 0.5, len(v))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", nargs="+")
    ap.add_argument("--base", default=None)
    ap.add_argument("--checkpoints", default="60,80,100,120")
    args = ap.parse_args()
    cps = [int(c) for c in args.checkpoints.split(",") if c] + ["end"]
    games = load(args.run_dir)
    arms = []
    for g in games:
        if g["arm"] not in arms:
            arms.append(g["arm"])
    print("runs:", " + ".join(args.run_dir), " games:", len(games))
    for c in cps:
        print()
        print("at move %s (medians): arm   n " % c + " ".join("%8s" % k for k in KEYS))
        for a in arms:
            rs = [g["_at"][c] for g in games if g["arm"] == a and c in g["_at"]]
            print(
                "                      %-4s %3d " % (a, len(rs))
                + " ".join("  " + med([r[k] for r in rs]) for k in KEYS)
            )
    if args.base and args.base in arms:
        base = {(g["seed"], g["ai"]): g for g in games if g["arm"] == args.base}
        for a in arms:
            if a == args.base:
                continue
            print()
            print("paired %s - %s (same seed and colour; mean +- se):" % (a, args.base))
            pairs = [(g, base[(g["seed"], g["ai"])]) for g in games if g["arm"] == a and (g["seed"], g["ai"]) in base]
            for c in cps:
                line = ["  @%-4s" % c]
                for k in ("terr_nk", "terr", "opp_terr", "ai_terr", "unsettled", "weak", "kill"):
                    d = [x["_at"][c][k] - y["_at"][c][k] for x, y in pairs if c in x["_at"] and c in y["_at"]]
                    line.append("%s %s" % (k, mean_se(d)))
                print(" | ".join(line))


if __name__ == "__main__":
    main()
