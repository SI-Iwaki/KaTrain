"""難解＋の自己対局ログから「戦略が最善手で終えた手番」を 1 局ずつ数え、同じ seed のアーム間で対の差を取る（KataGo 不要）。

最善手で終えた手番 = プールが空（admissible=0）＋ net 比べで最善手が勝った（Best move wins）。外し = Deviate / Near / Gamble /
Natural（自然な手への差し替え）/ Underdog / Overdraft の played。序盤の 9段委譲（Opening handoff）とヨセは別に数える。
対の差は同じ seed の局どうし（色・相手の段も同じ）。別の実行の同じアームどうし（--null RUN1:ARM RUN2:ARM）を雑音の物差しにする。
使い方: python best_turns_paired.py --run R1=<dir> --run R2=<dir> --pair R1:A,R1:N --pair R2:U,R2:UB --null R1:A,R2:A
"""
import argparse
import glob
import math
import os
import re
import statistics as st
from collections import defaultdict

ap = argparse.ArgumentParser()
ap.add_argument("--run", action="append", required=True, help="NAME=<selfplay dir>")
ap.add_argument("--pair", action="append", default=[], help="RUN:ARM,RUN:ARM（左 − 右）")
ap.add_argument("--null", action="append", default=[], help="RUN:ARM,RUN:ARM（同じ設定の別実行）")
args = ap.parse_args()

PLAYED = re.compile(r"\] (Deviate|Near|Natural|Gamble|Underdog|Overdraft): played")


def parse_log(path):
    c = defaultdict(float)
    cws = []
    block = None

    def close(b):
        if b is None:
            return
        txt = "\n".join(b)
        if "Opening handoff" in txt:
            c["opening"] += 1
            if "Natural: played" in txt:
                c["opening_natural"] += 1
            return
        c["turns"] += 1
        m = re.search(r"Spend: .*cost_weight=([\d.]+)", txt)
        cw = float(m.group(1)) if m else 1.0
        if "-> yose" in txt:
            c["yose"] += 1
        if PLAYED.search(txt):
            c["deviate"] += 1
            m = re.search(r"Natural: played \S+ \((mid|yose)", txt)
            if m:
                c[f"{m.group(1)}_natural"] += 1
            c["deviate_spend" if cw < 1.0 else "deviate_close"] += 1
        elif "Best move wins" in txt:
            c["best_net"] += 1
            c["best"] += 1
        elif re.search(r"Pool: .*admissible=0\b", txt):
            c["best_empty"] += 1
            c["best"] += 1
        else:
            c["other"] += 1
        if "Pool:" in txt:
            cws.append(cw)
            c["close_turns" if cw >= 1.0 else "spend_turns"] += 1

    for ln in open(path, encoding="utf-8", errors="replace"):
        if "Strategy]" not in ln:
            continue
        if "Enigma" in ln and "Waiting for regular analysis" in ln:
            close(block)
            block = []
        if block is not None:
            block.append(ln.rstrip("\n"))
    close(block)
    c["mean_cw"] = st.mean(cws) if cws else float("nan")
    return c


data = {}  # (run, arm) -> {seed: counts}
for spec in args.run:
    name, d = spec.split("=", 1)
    for f in glob.glob(os.path.join(d, "logs", "*.log")):
        arm, seed, _ = os.path.basename(f)[:-4].split("_")
        data.setdefault((name, arm), {})[int(seed)] = parse_log(f)

keys = ["turns", "best", "best_net", "best_empty", "deviate", "deviate_close", "deviate_spend", "close_turns", "spend_turns", "yose", "other", "opening", "opening_natural", "mid_natural", "yose_natural", "mean_cw"]
print("per game means")
for (run, arm), games in sorted(data.items()):
    n = len(games)
    print(f"  {run}:{arm:3s} n={n:2d} " + " ".join(f"{k}={st.mean(g[k] for g in games.values()):.2f}" for k in keys))

T975 = {23: 2.398, 22: 2.405, 21: 2.414}


def paired(a, b, label):
    ga, gb = data[tuple(a.split(":"))], data[tuple(b.split(":"))]
    seeds = sorted(set(ga) & set(gb))
    print(f"{label} {a} - {b} (n={len(seeds)}, 97.5% t)")
    for k in ("best", "deviate", "best_empty", "deviate_close", "deviate_spend", "close_turns", "mean_cw"):
        diffs = [ga[s][k] - gb[s][k] for s in seeds]
        m = st.mean(diffs)
        se = st.stdev(diffs) / math.sqrt(len(diffs))
        t = T975.get(len(diffs) - 1, 2.4)
        print(f"  {k:14s} mean={m:+.2f}  CI {m - t * se:+.2f}..{m + t * se:+.2f}")


for p in args.null:
    paired(*p.split(","), label="NULL")
for p in args.pair:
    paired(*p.split(","), label="PAIR")
